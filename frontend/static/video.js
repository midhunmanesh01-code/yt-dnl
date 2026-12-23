function videoId(value) {
    if (typeof value !== 'string' || value.length > 4096) return null;
    try {
        const url = new URL(value);
        if (!['http:', 'https:'].includes(url.protocol) || url.username || url.password) return null;
        let id;
        if (url.host === 'youtu.be') {
            id = url.pathname.slice(1).replace(/\/$/, '');
        } else if (['youtube.com', 'www.youtube.com', 'm.youtube.com', 'music.youtube.com'].includes(url.host)) {
            if (url.pathname === '/watch' && url.searchParams.getAll('v').length === 1) {
                id = url.searchParams.get('v');
            } else {
                id = url.pathname.match(/^\/(?:shorts|embed|live)\/([\w-]{11})\/?$/)?.[1];
            }
        }
        return id && /^[\w-]{11}$/.test(id) ? id : null;
    } catch {
        return null;
    }
}

const watchUrl = id => 'https://www.youtube.com/watch?v=' + id;

// Keep the original video link shape without tracking, playlists or credentials.
function sourceUrl(value) {
    const id = videoId(value);
    if (!id) return null;
    const url = new URL(value);
    return url.origin + url.pathname + (url.pathname === '/watch' ? '?v=' + id : '');
}

function thumbnailUrl(value, id) {
    if (typeof value !== 'string') return '';
    const match = value.match(/^https:\/\/i\.ytimg\.com\/(?:vi|vi_webp)\/([\w-]{11})\/[\w-]+\.(?:jpg|webp)(?=[?#]|$)/);
    return match && match[1] === id ? match[0] : '';
}

// The preview is reused as the user types. Stop its previous request and timer
// before starting a new one, even when the next URL has the same ID.
const activeCovers = new WeakMap();

function showCover(element, id, preferred, lazy = false) {
    activeCovers.get(element)?.();
    element.querySelector('img')?.remove();
    element.classList.remove('fetching');
    if (!id || !/^[\w-]{11}$/.test(id)) return;
    const base = 'https://i.ytimg.com/vi/' + id + '/';
    // Start with the small 16:9 image. History can reuse an already loaded URL.
    const urls = [...new Set([thumbnailUrl(preferred, id), base + 'mqdefault.jpg',
        base + 'hqdefault.jpg', base + 'maxresdefault.jpg'].filter(Boolean))];
    element.classList.add('fetching');
    function next() {
        if (!urls.length) {
            element.classList.remove('fetching');
            return;
        }
        const image = new Image();
        image.alt = '';
        image.crossOrigin = 'anonymous';
        image.referrerPolicy = 'no-referrer';
        if (lazy) image.loading = 'lazy';
        else image.fetchPriority = 'high';
        let timeout;
        function stop() {
            clearTimeout(timeout);
            image.onload = image.onerror = null;
            activeCovers.delete(element);
        }
        function cancel() {
            stop();
            image.removeAttribute('src');
            image.remove();
        }
        function fallback() {
            if (activeCovers.get(element) !== cancel) return;
            cancel();
            next();
        }
        activeCovers.set(element, cancel);
        image.onerror = fallback;
        image.onload = () => {
            if (activeCovers.get(element) !== cancel) return;
            // Unavailable renditions can return a successful 120x90 placeholder.
            if (image.naturalWidth <= 120 || image.naturalHeight <= 90) return fallback();
            stop();
            element.classList.remove('fetching');
            image.classList.add('loaded');
        };
        // Offscreen lazy history images may not have started loading yet.
        if (!lazy) timeout = setTimeout(fallback, 3500);
        element.append(image);
        image.src = urls.shift();
    }
    next();
}

function videoTitle(value) {
    return typeof value === 'string' && value.length <= 512 ? value.trim() : '';
}

function validSize(bytes) {
    return Number.isSafeInteger(bytes) && bytes > 0;
}

function displaySize(bytes) {
    const index = Math.min(4, Math.floor(Math.log10(bytes) / 3));
    return Number((bytes / 1000 ** index).toFixed(1)) + ' ' + ['B', 'kB', 'MB', 'GB', 'TB'][index];
}

// WebDownloader chooses streams. Bound the estimate by compatible source sizes,
// including audio for split MP4s. A source audio bitrate cannot predict an MP3.
function estimateSize(formats, quality) {
    if (!Array.isArray(formats)) return '';
    const tracks = formats.filter(track => typeof track?.hasVideo === 'boolean' &&
        typeof track.hasAudio === 'boolean');
    const bytes = track => validSize(track.filesize) ? track.filesize : track.filesizeApprox;
    const sizes = [];
    if (quality === 'mp3') {
        for (const track of tracks) {
            if (track.ext === 'mp3' && track.hasAudio && !track.hasVideo) sizes.push(bytes(track));
        }
    } else {
        const audio = tracks.filter(t => t.ext === 'm4a' && t.hasAudio && !t.hasVideo).map(bytes);
        const audioRange = audio.length && audio.every(validSize) ? [Math.min(...audio), Math.max(...audio)] : null;
        const target = parseInt(quality, 10);
        for (const track of tracks) {
            if (track.ext !== 'mp4' || !track.hasVideo || !Number.isInteger(track.height)) continue;
            const width = Number(/^(\d+)x\d+$/.exec(track.resolution)?.[1]);
            if (Math.min(width || Infinity, track.height) !== target) continue;
            const video = bytes(track);
            if (!validSize(video)) return '';
            if (track.hasAudio) {
                sizes.push(video);
            } else if (audioRange) {
                sizes.push(video + audioRange[0], video + audioRange[1]);
            }
        }
    }
    if (!sizes.length || !sizes.every(validSize)) return '';
    const low = displaySize(Math.min(...sizes));
    const high = displaySize(Math.max(...sizes));
    if (low === high) return 'Est. ' + low;
    const [value, unit] = low.split(' ');
    return 'Est. ' + (high.endsWith(' ' + unit) ? value : low) + '–' + high;
}
