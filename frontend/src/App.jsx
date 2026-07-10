import { useState, useEffect, useRef } from 'react';
import axios from 'axios';
import { Download, Music, Video, Search, CheckCircle, AlertCircle, PlaySquare, ListVideo } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';

function App() {
  const [url, setUrl] = useState('');
  const [format, setFormat] = useState('audio');
  const [status, setStatus] = useState('idle'); // idle, checking, info_ready, downloading, zipping, done, error
  const [info, setInfo] = useState(null);

  const [progress, setProgress] = useState('0%');
  const [currentItem, setCurrentItem] = useState(1);
  const [totalItems, setTotalItems] = useState(1);

  const [errorMsg, setErrorMsg] = useState('');
  const [taskId, setTaskId] = useState('');
  const [fileUrl, setFileUrl] = useState('');
  const [failedItems, setFailedItems] = useState([]);
  const [completedItems, setCompletedItems] = useState([]);

  const pollInterval = useRef(null);

  useEffect(() => {
    if (status === 'downloading' || status === 'zipping' || status === 'starting') {
      pollInterval.current = setInterval(async () => {
        try {
          const res = await axios.get(`http://localhost:8000/api/status/${taskId}`);
          const data = res.data;

          if (data.status === 'done') {
            setStatus('done');
            setProgress('100%');
            setFileUrl(`http://localhost:8000${data.file_url}`);
            if (data.failed_items) {
              setFailedItems(data.failed_items);
            }
            if (data.completed_items) {
              setCompletedItems(data.completed_items);
            }
            clearInterval(pollInterval.current);
          } else if (data.status === 'error') {
            setStatus('error');
            setErrorMsg(data.error || 'Unknown error');
            clearInterval(pollInterval.current);
          } else {
            setStatus(data.status);
            setProgress(data.progress || '0%');
            if (data.current_item) setCurrentItem(data.current_item);
            if (data.total_items) setTotalItems(data.total_items);
            if (data.failed_items) setFailedItems(data.failed_items);
            if (data.completed_items) setCompletedItems(data.completed_items);
          }
        } catch (e) {
          console.error("Polling error", e);
        }
      }, 1000);
    }

    return () => {
      if (pollInterval.current) clearInterval(pollInterval.current);
    };
  }, [status, taskId]);

  const handleAnalyze = async () => {
    if (!url.trim()) {
      setErrorMsg("Please enter a valid YouTube link.");
      setStatus('error');
      return;
    }

    setStatus('checking');
    setErrorMsg('');
    setInfo(null);

    try {
      const res = await axios.post('http://localhost:8000/api/info', { url });
      setInfo(res.data);
      setTotalItems(res.data.count);
      setStatus('info_ready');
    } catch (e) {
      setStatus('error');
      setErrorMsg(e.response?.data?.detail || 'Failed to fetch video information.');
    }
  };

  const handleDownload = async () => {
    setStatus('starting');
    setProgress('0%');
    setCurrentItem(1);
    setErrorMsg('');
    setFileUrl('');
    setFailedItems([]);
    setCompletedItems([]);

    try {
      const res = await axios.post('http://localhost:8000/api/download', { url, format, title: info?.title });
      setTaskId(res.data.task_id);
      setStatus('downloading');
    } catch (e) {
      setStatus('error');
      setErrorMsg('Failed to connect to the server.');
    }
  };

  const reset = () => {
    setStatus('idle');
    setUrl('');
    setInfo(null);
    setProgress('0%');
    setFileUrl('');
    setTaskId('');
    setFailedItems([]);
    setCompletedItems([]);
  };

  const formatDuration = (seconds) => {
    if (!seconds) return 'Unknown';
    const h = Math.floor(seconds / 3600);
    const m = Math.floor((seconds % 3600) / 60);
    const s = Math.floor(seconds % 60);
    if (h > 0) return `${h}:${m.toString().padStart(2, '0')}:${s.toString().padStart(2, '0')}`;
    return `${m}:${s.toString().padStart(2, '0')}`;
  };

  return (
    <div className="layout-container">
      <div className="background-shapes">
        <div className="shape shape-1"></div>
        <div className="shape shape-2"></div>
        <div className="shape shape-3"></div>
      </div>

      <div className="main-content">
        {/* LEFT/TOP NAVIGATION BAR */}
        <motion.div
          initial={{ x: -30, opacity: 0 }}
          animate={{ x: 0, opacity: 1 }}
          transition={{ duration: 0.6, ease: "easeOut" }}
          className="sidebar glass-panel"
        >
          <div className="header">
            <div className="logo-container">
              <div className="logo-icon">
                <Download size={28} color="#fff" />
              </div>
              <h1>Orbit DL</h1>
            </div>
            <p className="subtitle">Unlimited speed downloading</p>
          </div>

          <div className="input-group">
            <input
              type="text"
              placeholder="Paste YouTube link..."
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              disabled={status === 'downloading' || status === 'starting' || status === 'zipping'}
              onKeyDown={(e) => {
                if (e.key === 'Enter') handleAnalyze();
              }}
            />
            {status !== 'downloading' && status !== 'starting' && status !== 'zipping' && (
              <button className="btn-icon-primary" onClick={handleAnalyze} disabled={status === 'checking'}>
                {status === 'checking' ? <div className="spinner" /> : <Search size={20} />}
              </button>
            )}
          </div>

          {info && (
            <div className="info-summary fadeIn">
              <div className="info-badge">
                {info.is_playlist ? <ListVideo size={18} /> : <PlaySquare size={18} />}
                <span>{info.is_playlist ? 'Playlist' : 'Single Video'}</span>
              </div>
              <h3 className="info-title">{info.title}</h3>
              <p className="info-count">Contains {info.count} item{info.count > 1 ? 's' : ''}</p>
            </div>
          )}

          <div className="toggle-container">
            <div className="toggle-label">Output Format</div>
            <div className="toggle-wrapper">
              <div className={`toggle-option ${format === 'audio' ? 'active' : ''}`} onClick={() => {
                if (status !== 'downloading' && status !== 'starting' && status !== 'zipping') setFormat('audio');
              }}>
                <Music size={18} />
                <span>.m4a</span>
              </div>
              <div className={`toggle-option ${format === 'mp3' ? 'active' : ''}`} onClick={() => {
                if (status !== 'downloading' && status !== 'starting' && status !== 'zipping') setFormat('mp3');
              }}>
                <Music size={18} />
                <span>.mp3</span>
              </div>
              <div className={`toggle-option ${format === 'video' ? 'active' : ''}`} onClick={() => {
                if (status !== 'downloading' && status !== 'starting' && status !== 'zipping') setFormat('video');
              }}>
                <Video size={18} />
                <span>.mp4</span>
              </div>
              <motion.div
                className="toggle-slider"
                layout
                transition={{ type: "spring", stiffness: 500, damping: 30 }}
                initial={false}
                animate={{
                  x: format === 'audio' ? '0%' : format === 'mp3' ? '100%' : '200%'
                }}
              />
            </div>
          </div>

          <div className="action-area">
            {(status === 'info_ready' || status === 'error' && info) && (
              <motion.button
                initial={{ opacity: 0, scale: 0.9 }}
                animate={{ opacity: 1, scale: 1 }}
                whileHover={{ scale: 1.02 }}
                whileTap={{ scale: 0.98 }}
                className="btn-primary"
                onClick={handleDownload}
              >
                <Download size={20} />
                Download Zip
              </motion.button>
            )}

            {(status === 'starting' || status === 'downloading' || status === 'zipping') && (
              <motion.div
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                className="progress-container"
              >
                <div className="progress-info">
                  <span className="status-text">
                    {status === 'starting' && 'Initializing...'}
                    {status === 'downloading' && 'Downloading files...'}
                    {status === 'zipping' && 'Compressing ZIP...'}
                  </span>
                  <span className="progress-text">{progress}</span>
                </div>
                {info && info.count > 1 && (
                  <div className="multi-item-progress">
                    Downloading {currentItem} of {totalItems} items
                  </div>
                )}
                <div className="progress-bar-bg">
                  <motion.div
                    className="progress-bar-fill"
                    initial={{ width: '0%' }}
                    animate={{ width: status === 'zipping' ? '100%' : (progress.includes('%') ? progress : '0%') }}
                  />
                </div>
              </motion.div>
            )}

            {status === 'done' && (
              <motion.div
                initial={{ opacity: 0, y: 10 }}
                animate={{ opacity: 1, y: 0 }}
                className="success-container"
              >
                <div className="success-icon">
                  <CheckCircle size={48} color="#10b981" />
                </div>
                <h3>Download Complete!</h3>
                <div className="success-actions">
                  <a href={fileUrl} download className="btn-success">
                    <Download size={20} />
                    Save ZIP
                  </a>
                  <button onClick={reset} className="btn-secondary">
                    Reset
                  </button>
                </div>
              </motion.div>
            )}

            {status === 'error' && (
              <div className="error-message">
                <AlertCircle size={18} />
                <span>{errorMsg}</span>
              </div>
            )}
          </div>
        </motion.div>

        {/* RIGHT/PREVIEW AREA */}
        <motion.div
          initial={{ y: 30, opacity: 0 }}
          animate={{ y: 0, opacity: 1 }}
          transition={{ duration: 0.6, delay: 0.2, ease: "easeOut" }}
          className="preview-panel glass-panel"
        >
          {!info && status !== 'checking' && (
            <div className="empty-state">
              <Search size={64} className="empty-icon" />
              <h2>Ready to Download</h2>
              <p>Paste a YouTube link on the left and click the search button to preview the video or playlist.</p>
            </div>
          )}

          {status === 'checking' && (
            <div className="empty-state">
              <div className="large-spinner"></div>
              <h2>Analyzing Link...</h2>
              <p>Fetching metadata for your content.</p>
            </div>
          )}

          {info && (
            <div className="preview-list">
              <div className="list-header">
                <h2>{info.is_playlist ? 'Playlist Preview' : 'Video Preview'}</h2>
                <span className="badge">{info.count} item{info.count > 1 ? 's' : ''}</span>
              </div>
              <div className="list-container">
                {info.entries.map((entry, idx) => {
                  const isCurrent = (status === 'downloading' || status === 'zipping') && currentItem === idx + 1;
                  const isFailed = failedItems.some(f => entry.id && f.includes(entry.id));
                  const isCompleted = completedItems.includes(entry.id) || (status === 'done' && !isFailed);

                  let cardClass = 'preview-card';
                  if (isCurrent) cardClass += ' active-downloading';
                  else if (isCompleted) cardClass += ' completed-item';
                  else if (isFailed) cardClass += ' failed-item';

                  return (
                    <motion.div
                      initial={{ opacity: 0, scale: 0.9 }}
                      animate={{ opacity: 1, scale: 1 }}
                      transition={{ delay: idx * 0.05 }}
                      key={idx}
                      className={cardClass}
                    >
                      <div className="item-number">{idx + 1}</div>
                      <div className="thumbnail-wrapper">
                        {entry.thumbnail ? (
                          <img src={entry.thumbnail} alt={entry.title} loading="lazy" />
                        ) : (
                          <div className="no-thumbnail"><Music size={32} /></div>
                        )}
                        <span className="duration-badge">{formatDuration(entry.duration)}</span>

                        {isCurrent && (
                          <div className="downloading-overlay">
                            <div className="pulse-dot"></div>
                            Downloading
                          </div>
                        )}
                        {isCompleted && !isCurrent && (
                          <div className="downloading-overlay completed">
                            <CheckCircle size={14} />
                            Done
                          </div>
                        )}
                        {isFailed && !isCurrent && (
                          <div className="downloading-overlay failed">
                            <AlertCircle size={14} />
                            Failed
                          </div>
                        )}
                      </div>
                      <div className="card-details">
                        <h4 title={entry.title}>{entry.title || `Video ${idx + 1}`}</h4>
                      </div>
                    </motion.div>
                  )
                })}
              </div>
            </div>
          )}
        </motion.div>

      </div>
    </div>
  );
}

export default App;
