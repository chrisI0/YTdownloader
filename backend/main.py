import os
import uuid
import threading
import json
import zipfile
import shutil
import re
import requests
from bs4 import BeautifulSoup
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
import yt_dlp
import spotipy
from spotipy.oauth2 import SpotifyClientCredentials

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

tasks = {}

class InfoRequest(BaseModel):
    url: str
    spotify_client_id: str = None
    spotify_client_secret: str = None

class DownloadRequest(BaseModel):
    url: str
    format: str  # 'audio' or 'video' or 'mp3' or 'aac'
    title: str = None
    spotify_client_id: str = None
    spotify_client_secret: str = None

def tag_metadata(file_path: str, title: str, artist: str, album: str, cover_bytes: bytes = None):
    ext = os.path.splitext(file_path)[1].lower()
    if ext == '.mp3':
        from mutagen.easyid3 import EasyID3
        from mutagen.id3 import ID3, APIC
        from mutagen.mp3 import MP3
        audio = MP3(file_path, ID3=ID3)
        try:
            audio.add_tags()
        except:
            pass
        if cover_bytes:
            audio.tags.add(APIC(
                mime='image/jpeg',
                type=3,
                desc='Cover',
                data=cover_bytes
            ))
        audio.save()
        easy = EasyID3(file_path)
        easy['title'] = title
        easy['artist'] = artist
        easy['album'] = album
        easy.save()
    elif ext in ('.m4a', '.mp4', '.aac'):
        from mutagen.mp4 import MP4, MP4Cover
        try:
            audio = MP4(file_path)
            audio['\xa9nam'] = title
            audio['\xa9ART'] = artist
            audio['\xa9alb'] = album
            if cover_bytes:
                audio['covr'] = [MP4Cover(cover_bytes, imageformat=MP4Cover.FORMAT_JPEG)]
            audio.save()
        except Exception as e:
            print("Could not tag MP4 tags:", e)

def parse_spotify_unauthenticated(url: str):
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    r = requests.get(url, headers=headers, timeout=15)
    if r.status_code != 200:
        raise Exception(f"Failed to fetch Spotify page: {r.status_code}")
    soup = BeautifulSoup(r.text, 'html.parser')
    
    og_title_tag = soup.find("meta", property="og:title")
    og_desc_tag = soup.find("meta", property="og:description")
    og_image_tag = soup.find("meta", property="og:image")
    
    og_title = og_title_tag["content"] if og_title_tag else ""
    og_desc = og_desc_tag["content"] if og_desc_tag else ""
    og_image = og_image_tag["content"] if og_image_tag else ""
    
    if "/track/" in url:
        title = og_title
        artist = "Unknown Artist"
        album = "Unknown Album"
        
        desc_parts = [p.strip() for p in re.split(r'·|•', og_desc)]
        if len(desc_parts) >= 1:
            artist = desc_parts[0]
        if len(desc_parts) >= 2:
            if desc_parts[1].lower() != "song":
                album = desc_parts[1]
                
        if " - song and lyrics by " in title:
            title = title.split(" - song and lyrics by ")[0]
            
        full_title = f"{artist} - {title}"
        return {
            'is_playlist': False,
            'title': title,
            'count': 1,
            'entries': [{
                'id': url,
                'title': full_title,
                'duration': 0,
                'thumbnail': og_image,
                'artist': artist,
                'song_title': title,
                'album': album
            }]
        }
    elif "/album/" in url:
        album_title = og_title
        if " - Album by " in album_title:
            album_title = album_title.split(" - Album by ")[0]
        elif " | Spotify" in album_title:
            album_title = album_title.split(" | Spotify")[0]
            
        desc_parts = [p.strip() for p in re.split(r'·|•', og_desc)]
        artist = desc_parts[0] if len(desc_parts) >= 1 else "Unknown Artist"
        
        entries = []
        for a in soup.find_all("a"):
            href = a.get("href", "")
            if "/track/" in href:
                track_name = a.text.strip()
                track_id = href.split("/track/")[-1].split("?")[0]
                full_track_url = f"https://open.spotify.com/track/{track_id}"
                entries.append({
                    'id': full_track_url,
                    'title': f"{artist} - {track_name}",
                    'duration': 0,
                    'thumbnail': og_image,
                    'artist': artist,
                    'song_title': track_name,
                    'album': album_title
                })
                
        seen = set()
        unique_entries = []
        for entry in entries:
            if entry['id'] not in seen:
                seen.add(entry['id'])
                unique_entries.append(entry)
                
        return {
            'is_playlist': True,
            'title': album_title,
            'count': len(unique_entries),
            'entries': unique_entries
        }
    else:
        raise Exception("Scraping playlists without Spotify API keys is not supported. Please configure your Spotify Client ID & Secret in Settings.")

def parse_spotify_authenticated(url: str, client_id: str, client_secret: str):
    auth_manager = SpotifyClientCredentials(client_id=client_id, client_secret=client_secret)
    sp = spotipy.Spotify(auth_manager=auth_manager)
    
    if "/track/" in url:
        track_id = url.split("/track/")[-1].split("?")[0]
        track = sp.track(track_id)
        title = track["name"]
        artist = track["artists"][0]["name"]
        album = track["album"]["name"]
        cover_url = track["album"]["images"][0]["url"] if track["album"]["images"] else None
        duration = track["duration_ms"] // 1000
        
        full_title = f"{artist} - {title}"
        return {
            'is_playlist': False,
            'title': title,
            'count': 1,
            'entries': [{
                'id': url,
                'title': full_title,
                'duration': duration,
                'thumbnail': cover_url,
                'artist': artist,
                'song_title': title,
                'album': album
            }]
        }
    elif "/album/" in url:
        album_id = url.split("/album/")[-1].split("?")[0]
        album = sp.album(album_id)
        album_title = album["name"]
        artist = album["artists"][0]["name"]
        cover_url = album["images"][0]["url"] if album["images"] else None
        
        entries = []
        for track in album["tracks"]["items"]:
            title = track["name"]
            track_id = track["id"]
            full_track_url = f"https://open.spotify.com/track/{track_id}"
            entries.append({
                'id': full_track_url,
                'title': f"{artist} - {title}",
                'duration': track["duration_ms"] // 1000,
                'thumbnail': cover_url,
                'artist': artist,
                'song_title': title,
                'album': album_title
            })
        return {
            'is_playlist': True,
            'title': album_title,
            'count': len(entries),
            'entries': entries
        }
    elif "/playlist/" in url:
        playlist_id = url.split("/playlist/")[-1].split("?")[0]
        playlist = sp.playlist(playlist_id)
        playlist_title = playlist["name"]
        cover_url = playlist["images"][0]["url"] if playlist["images"] else None
        
        entries = []
        results = playlist["tracks"]
        while results:
            for item in results["items"]:
                track = item["track"]
                if not track:
                    continue
                title = track["name"]
                track_artist = track["artists"][0]["name"] if track["artists"] else "Unknown Artist"
                track_id = track["id"]
                full_track_url = f"https://open.spotify.com/track/{track_id}"
                track_cover = track["album"]["images"][0]["url"] if track["album"]["images"] else cover_url
                entries.append({
                    'id': full_track_url,
                    'title': f"{track_artist} - {title}",
                    'duration': track["duration_ms"] // 1000,
                    'thumbnail': track_cover,
                    'artist': track_artist,
                    'song_title': title,
                    'album': track["album"]["name"]
                })
            if results["next"]:
                results = sp.next(results)
            else:
                break
                
        return {
            'is_playlist': True,
            'title': playlist_title,
            'count': len(entries),
            'entries': entries
        }
    else:
        raise Exception("Invalid Spotify URL")

@app.post("/api/info")
def get_info(req: InfoRequest):
    if "spotify.com" in req.url:
        try:
            if req.spotify_client_id and req.spotify_client_secret:
                return parse_spotify_authenticated(req.url, req.spotify_client_id, req.spotify_client_secret)
            else:
                return parse_spotify_unauthenticated(req.url)
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e))

    ydl_opts = {
        'extract_flat': 'in_playlist',
        'quiet': True,
        'no_warnings': True,
        'ignoreerrors': True,
        'socket_timeout': 15,
    }
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(req.url, download=False)
            
            if not info:
                raise Exception("Could not fetch information for this URL. It might be age-restricted or strictly unavailable.")
            
            entries = []
            if 'entries' in info:
                for idx, entry in enumerate(info['entries']):
                    if entry:
                        entries.append({
                            'id': entry.get('id'),
                            'title': entry.get('title'),
                            'duration': entry.get('duration'),
                            'thumbnail': entry.get('thumbnails', [{}])[-1].get('url') if entry.get('thumbnails') else None
                        })
                return {
                    'is_playlist': True,
                    'title': info.get('title'),
                    'count': len(entries),
                    'entries': entries
                }
            else:
                entries.append({
                    'id': info.get('id'),
                    'title': info.get('title'),
                    'duration': info.get('duration'),
                    'thumbnail': info.get('thumbnail')
                })
                return {
                    'is_playlist': False,
                    'title': info.get('title'),
                    'count': 1,
                    'entries': entries
                }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

def download_task(task_id: str, url: str, format: str, spotify_client_id: str = None, spotify_client_secret: str = None):
    tasks[task_id]['status'] = 'downloading'
    download_dir = os.path.join("downloads", task_id)
    os.makedirs(download_dir, exist_ok=True)
    
    if "spotify.com" in url:
        if spotify_client_id and spotify_client_secret:
            try:
                spotdl_format = 'mp3'
                if format == 'audio' or format == 'm4a':
                    spotdl_format = 'm4a'
                elif format == 'aac':
                    spotdl_format = 'm4a'
                elif format == 'flac':
                    spotdl_format = 'flac'
                elif format == 'mp3':
                    spotdl_format = 'mp3'
                else:
                    spotdl_format = 'mp3'
                
                spotdl_exe = os.path.join("venv", "Scripts", "spotdl.exe")
                if not os.path.exists(spotdl_exe):
                    spotdl_exe = "spotdl"
                
                cmd = [
                    spotdl_exe,
                    url,
                    "--format", spotdl_format,
                    "--output", os.path.join(download_dir, "{artists} - {title}.{output-ext}")
                ]
                
                env = os.environ.copy()
                env["SPOTIPY_CLIENT_ID"] = spotify_client_id
                env["SPOTIPY_CLIENT_SECRET"] = spotify_client_secret
                
                import subprocess
                tasks[task_id]['progress'] = 'Running spotdl...'
                process = subprocess.Popen(
                    cmd,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                    env=env,
                    universal_newlines=True
                )
                
                for line in process.stdout:
                    if "Downloading" in line:
                        tasks[task_id]['progress'] = line.strip()
                        try:
                            parts = line.split("Downloading")[1].split(":")[0].strip().split("/")
                            if len(parts) == 2:
                                tasks[task_id]['current_item'] = int(parts[0])
                                tasks[task_id]['total_items'] = int(parts[1])
                                pct = int(int(parts[0]) / int(parts[1]) * 100)
                                tasks[task_id]['progress'] = f"Downloading track {parts[0]} of {parts[1]} ({pct}%)"
                        except:
                            pass
                
                process.wait()
                if process.returncode != 0:
                    raise Exception(f"spotdl failed with exit code {process.returncode}")
                
                if format == 'aac':
                    tasks[task_id]['progress'] = 'Converting to AAC...'
                    for file in os.listdir(download_dir):
                        if file.endswith('.m4a'):
                            m4a_path = os.path.join(download_dir, file)
                            aac_path = os.path.join(download_dir, file[:-4] + '.aac')
                            ffmpeg_cmd = ['ffmpeg', '-y', '-i', m4a_path, '-codec', 'copy', aac_path]
                            subprocess.run(ffmpeg_cmd, capture_output=True)
                            os.remove(m4a_path)
                            
                tasks[task_id]['status'] = 'zipping'
                tasks[task_id]['progress'] = 'Zipping files...'
                zip_filename = os.path.join("downloads", f"{task_id}.zip")
                with zipfile.ZipFile(zip_filename, 'w', zipfile.ZIP_DEFLATED) as zipf:
                    for root, dirs, files in os.walk(download_dir):
                        for file in files:
                            file_path = os.path.join(root, file)
                            arcname = os.path.relpath(file_path, download_dir)
                            zipf.write(file_path, arcname)
                shutil.rmtree(download_dir)
                tasks[task_id]['status'] = 'done'
                tasks[task_id]['file_url'] = f"/api/file/{task_id}"
                
            except Exception as e:
                tasks[task_id]['status'] = 'error'
                tasks[task_id]['error'] = str(e)
                if os.path.exists(download_dir):
                    shutil.rmtree(download_dir)
            return
        else:
            try:
                info = parse_spotify_unauthenticated(url)
                entries = info['entries']
                total = len(entries)
                tasks[task_id]['total_items'] = total
                
                for idx, entry in enumerate(entries):
                    tasks[task_id]['current_item'] = idx + 1
                    pct = int(idx / total * 100)
                    tasks[task_id]['progress'] = f"Downloading track {idx + 1} of {total} ({pct}%)"
                    
                    query = f"ytsearch1:{entry['title']}"
                    ydl_opts = {
                        'outtmpl': os.path.join(download_dir, f"{entry['title']}.%(ext)s"),
                        'quiet': True,
                        'no_warnings': True,
                    }
                    
                    if format == 'audio' or format == 'm4a':
                        ydl_opts['format'] = 'm4a/bestaudio/best'
                    elif format == 'mp3':
                        ydl_opts['format'] = 'bestaudio/best'
                        ydl_opts['postprocessors'] = [{
                            'key': 'FFmpegExtractAudio',
                            'preferredcodec': 'mp3',
                            'preferredquality': '192',
                        }]
                    elif format == 'aac':
                        ydl_opts['format'] = 'bestaudio/best'
                        ydl_opts['postprocessors'] = [{
                            'key': 'FFmpegExtractAudio',
                            'preferredcodec': 'aac',
                            'preferredquality': '256',
                        }]
                    else:
                        ydl_opts['format'] = 'best[ext=mp4]/best'
                        
                    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                        ydl.download([query])
                        
                    try:
                        downloaded_file = None
                        for file in os.listdir(download_dir):
                            if file.startswith(entry['title']):
                                downloaded_file = os.path.join(download_dir, file)
                                break
                        
                        if downloaded_file:
                            cover_bytes = None
                            if entry['thumbnail']:
                                try:
                                    cover_bytes = requests.get(entry['thumbnail'], timeout=10).content
                                except:
                                    pass
                            tag_metadata(downloaded_file, entry['song_title'], entry['artist'], entry['album'], cover_bytes)
                            tasks[task_id]['completed_items'].append(entry['id'])
                    except Exception as tag_err:
                        print("Tagging error:", tag_err)
                        
                tasks[task_id]['status'] = 'zipping'
                tasks[task_id]['progress'] = 'Zipping files...'
                zip_filename = os.path.join("downloads", f"{task_id}.zip")
                with zipfile.ZipFile(zip_filename, 'w', zipfile.ZIP_DEFLATED) as zipf:
                    for root, dirs, files in os.walk(download_dir):
                        for file in files:
                            file_path = os.path.join(root, file)
                            arcname = os.path.relpath(file_path, download_dir)
                            zipf.write(file_path, arcname)
                shutil.rmtree(download_dir)
                tasks[task_id]['status'] = 'done'
                tasks[task_id]['file_url'] = f"/api/file/{task_id}"
                
            except Exception as e:
                tasks[task_id]['status'] = 'error'
                tasks[task_id]['error'] = str(e)
                if os.path.exists(download_dir):
                    shutil.rmtree(download_dir)
            return

    # YouTube URL handling
    ydl_opts = {
        'outtmpl': os.path.join(download_dir, '%(title)s.%(ext)s'),
        'noplaylist': False,
        'quiet': False,
        'no_warnings': True,
        'ignoreerrors': True,
    }

    class YdlLogger:
        def debug(self, msg): pass
        def info(self, msg): pass
        def warning(self, msg): pass
        def error(self, msg):
            import re
            ansi_escape = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')
            clean_msg = ansi_escape.sub('', msg).strip()
            if "ERROR:" in clean_msg:
                match = re.search(r'\[.*?\] (.*?):', clean_msg)
                if match:
                    vid = match.group(1).strip()
                    if vid and vid not in tasks[task_id]['failed_items']:
                        tasks[task_id]['failed_items'].append(vid)
                else:
                    if not any(clean_msg in err for err in tasks[task_id]['failed_items']):
                        tasks[task_id]['failed_items'].append(clean_msg)

    ydl_opts['logger'] = YdlLogger()
    
    if format == 'audio' or format == 'm4a':
        ydl_opts['format'] = 'm4a/bestaudio/best'
    elif format == 'mp3':
        ydl_opts['format'] = 'bestaudio/best'
        ydl_opts['postprocessors'] = [{
            'key': 'FFmpegExtractAudio',
            'preferredcodec': 'mp3',
            'preferredquality': '192',
        }]
    elif format == 'aac':
        ydl_opts['format'] = 'bestaudio/best'
        ydl_opts['postprocessors'] = [{
            'key': 'FFmpegExtractAudio',
            'preferredcodec': 'aac',
            'preferredquality': '256',
        }]
    else:
        ydl_opts['format'] = 'best[ext=mp4]/best'
        
    def my_hook(d):
        if d['status'] == 'downloading':
            try:
                import re
                ansi_escape = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')
                percent_str = ansi_escape.sub('', d.get('_percent_str', '0%')).strip()
                tasks[task_id]['progress'] = percent_str
                
                info_dict = d.get('info_dict', {})
                n_entries = info_dict.get('n_entries', 1)
                playlist_index = info_dict.get('playlist_index', 1)
                
                tasks[task_id]['total_items'] = n_entries
                tasks[task_id]['current_item'] = playlist_index
            except:
                pass
        elif d['status'] == 'finished':
            tasks[task_id]['progress'] = '100%'
            current_id = d.get('info_dict', {}).get('id')
            if current_id and current_id not in tasks[task_id]['completed_items']:
                tasks[task_id]['completed_items'].append(current_id)

    ydl_opts['progress_hooks'] = [my_hook]

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            ydl.download([url])
        
        tasks[task_id]['status'] = 'zipping'
        tasks[task_id]['progress'] = 'Zipping files...'
        
        zip_filename = os.path.join("downloads", f"{task_id}.zip")
        with zipfile.ZipFile(zip_filename, 'w', zipfile.ZIP_DEFLATED) as zipf:
            for root, dirs, files in os.walk(download_dir):
                for file in files:
                    file_path = os.path.join(root, file)
                    arcname = os.path.relpath(file_path, download_dir)
                    zipf.write(file_path, arcname)
                    
        shutil.rmtree(download_dir)
        tasks[task_id]['status'] = 'done'
        tasks[task_id]['file_url'] = f"/api/file/{task_id}"
        
    except Exception as e:
        tasks[task_id]['status'] = 'error'
        tasks[task_id]['error'] = str(e)
        if os.path.exists(download_dir):
            shutil.rmtree(download_dir)

@app.post("/api/download")
def start_download(req: DownloadRequest):
    task_id = str(uuid.uuid4())
    tasks[task_id] = {
        'status': 'starting',
        'progress': '0%',
        'current_item': 1,
        'total_items': 1,
        'title': req.title or 'download',
        'file_url': None,
        'failed_items': [],
        'completed_items': [],
        'error': None
    }
    thread = threading.Thread(target=download_task, args=(task_id, req.url, req.format, req.spotify_client_id, req.spotify_client_secret))
    thread.start()
    return {"task_id": task_id}

@app.get("/api/status/{task_id}")
def get_status(task_id: str):
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")
    return tasks[task_id]

@app.get("/api/file/{task_id}")
def get_file(task_id: str):
    zip_filename = os.path.join("downloads", f"{task_id}.zip")
    if not os.path.exists(zip_filename):
        raise HTTPException(status_code=404, detail="File not found")
        
    title_raw = tasks.get(task_id, {}).get('title', 'download')
    safe_title = "".join(c for c in title_raw if c.isalnum() or c in (' ', '-', '_')).strip()
    safe_title = safe_title if safe_title else f"download_{task_id[:8]}"
    
    return FileResponse(zip_filename, media_type='application/zip', filename=f"{safe_title}.zip")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)
