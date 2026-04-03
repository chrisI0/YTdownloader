import os
import uuid
import threading
import json
import zipfile
import shutil
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel
import yt_dlp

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

class DownloadRequest(BaseModel):
    url: str
    format: str  # 'audio' or 'video'
    title: str = None

@app.post("/api/info")
def get_info(req: InfoRequest):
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
                # Playlist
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
                # Single video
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


def download_task(task_id: str, url: str, format: str):
    tasks[task_id]['status'] = 'downloading'
    download_dir = os.path.join("downloads", task_id)
    os.makedirs(download_dir, exist_ok=True)
    
    ydl_opts = {
        'outtmpl': os.path.join(download_dir, '%(title)s.%(ext)s'),
        'noplaylist': False, # Allow playlist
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
    
    if format == 'audio':
        ydl_opts['format'] = 'm4a/bestaudio/best'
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
        
        # Create a zip file
        zip_filename = os.path.join("downloads", f"{task_id}.zip")
        with zipfile.ZipFile(zip_filename, 'w', zipfile.ZIP_DEFLATED) as zipf:
            for root, dirs, files in os.walk(download_dir):
                for file in files:
                    file_path = os.path.join(root, file)
                    arcname = os.path.relpath(file_path, download_dir)
                    zipf.write(file_path, arcname)
                    
        # Clean up directory
        shutil.rmtree(download_dir)
        
        tasks[task_id]['status'] = 'done'
        tasks[task_id]['file_url'] = f"/api/file/{task_id}"
        
    except Exception as e:
        tasks[task_id]['status'] = 'error'
        tasks[task_id]['error'] = str(e)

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
    thread = threading.Thread(target=download_task, args=(task_id, req.url, req.format))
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
