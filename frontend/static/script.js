const downloadForm = document.querySelector('.download-form');
const urlInput = document.getElementById('url-input');
const qualityModal = document.getElementById('quality-modal');
const submitButton = document.getElementById('submit-button');
const recovery = document.getElementById('recovery');
const progress = document.getElementById('conversion-progress');
const primary = providers[downloadForm.dataset.provider];
providers.wake();
document.querySelector('.splash').classList.toggle('night', matchMedia('(prefers-color-scheme: dark)').matches);
document.getElementById('wake-privacy').hidden = !downloadForm.dataset.backend;
document.getElementById('direct-privacy').hidden = primary !== providers.direct;
document.getElementById('backup-privacy').hidden = primary !== providers.ytdlp;
const reset = downloadForm.querySelector('[type=reset]');
const buttonLabel = submitButton.querySelector('span');
const paste = document.getElementById('paste');
const preview = document.getElementById('preview');
const previewTitle = document.getElementById('video-title');
const previewInfo = document.getElementById('video-info');
const cover = preview.querySelector('.cover');
const duration = document.getElementById('duration');
const sourceLink = document.getElementById('video-source');
const helper = document.getElementById('helper-text');
const hint = helper.textContent;
const sizeNote = document.getElementById('size-note');

const historyList = downloadHistory(entry => {
    if (submitButton.disabled) return;
    urlInput.value = entry.url;
    clearResult();
    updatePreview(entry);
    downloadForm.scrollIntoView({block: 'nearest'});
    downloadVideo(entry.quality);
});

let currentId = null;
let metadata = {};
let timer;
let pending;

// Keep only display fields and estimates in this tab. Provider payloads can
// include expiring URLs and are never stored in the cache or localStorage.
const previewCache = new Map();
const previewLifetime = 5 * 60 * 1000;
const formatButtons = [...qualityModal.querySelectorAll('[data-quality]')];

function updatePreview(entry = null) {
    const id = videoId(urlInput.value.trim());
    paste.hidden = Boolean(urlInput.value);
    reset.hidden = !paste.hidden;
    if (id === currentId && !entry) return;
    currentId = id;
    clearTimeout(timer);
    pending?.abort();
    pending = null;
    metadata = {};
    preview.hidden = true;
    preview.classList.remove('loading', 'ready');
    preview.setAttribute('aria-busy', 'false');
    duration.textContent = '';
    sourceLink.hidden = true;
    previewTitle.removeAttribute('title');
    showCover(cover, null);
    for (const label of qualityModal.querySelectorAll('small')) label.textContent = '';
    if (!id || primary !== providers.direct) return;
    preview.hidden = false;
    sourceLink.href = watchUrl(id);
    sizeNote.textContent = 'Size estimates unavailable.';
    if (entry) {
        metadata = {title: entry.title, thumbnail: entry.thumbnail};
        previewTitle.textContent = entry.title || 'YouTube video';
        previewInfo.textContent = 'From download history';
        showCover(cover, id, entry.thumbnail);
        preview.classList.add('ready');
        sourceLink.hidden = false;
        return;
    }
    showCover(cover, id);
    const cached = previewCache.get(id);
    if (cached && cached.expires > Date.now()) {
        renderDetails(cached);
        preview.classList.add('ready');
        return;
    }
    previewCache.delete(id);
    preview.classList.add('loading');
    preview.setAttribute('aria-busy', 'true');
    sizeNote.textContent = 'Checking sizes… You can select a format now.';
    previewTitle.textContent = 'Loading preview…';
    previewInfo.textContent = 'You can choose a format now.';
    timer = setTimeout(() => loadPreview(id), 160);
}

function renderDetails(details) {
    metadata = {title: details.title, thumbnail: details.thumbnail};
    previewTitle.textContent = previewTitle.title = details.title;
    previewInfo.textContent = details.uploader;
    duration.textContent = details.duration;
    sourceLink.hidden = false;
    for (const button of formatButtons) {
        button.querySelector('small').textContent = details.sizes[button.dataset.quality];
    }
    sizeNote.textContent = Object.values(details.sizes).some(Boolean)
        ? 'Estimates use source track sizes. Final sizes can vary.'
        : 'Size estimates unavailable.';
}

async function loadPreview(id) {
    const controller = new AbortController();
    pending = controller;
    try {
        const data = await providers.info(watchUrl(id), controller);
        if (controller !== pending || id !== currentId || controller.signal.aborted) return;
        if (data.id !== id || !videoTitle(data.title)) throw new Error();
        const details = {
            title: videoTitle(data.title),
            uploader: videoTitle(data.uploader),
            duration: typeof data.duration === 'string' && /^(?:\d+:){1,2}\d{2}$/.test(data.duration)
                ? data.duration : '',
            thumbnail: thumbnailUrl(data.thumbnail, id) || 'https://i.ytimg.com/vi/' + id + '/mqdefault.jpg',
            sizes: Object.fromEntries(formatButtons.map(({dataset: {quality}}) =>
                [quality, estimateSize(data.formats, quality)])),
            expires: Date.now() + previewLifetime
        };
        if (previewCache.size >= 32) previewCache.delete(previewCache.keys().next().value);
        previewCache.set(id, details);
        renderDetails(details);
    } catch {
        if (controller !== pending || id !== currentId) return;
        previewTitle.textContent = 'Preview unavailable';
        previewInfo.textContent = 'You can still try downloading.';
        sizeNote.textContent = 'Size estimates unavailable.';
    } finally {
        if (controller === pending) {
            pending = null;
            preview.classList.replace('loading', 'ready');
            preview.setAttribute('aria-busy', 'false');
        }
    }
}

function clearResult() {
    recovery.hidden = progress.hidden = true;
    recovery.onclick = null;
    helper.textContent = videoId(urlInput.value.trim()) ? '' : hint;
    helper.classList.remove('error');
    urlInput.removeAttribute('aria-invalid');
}

urlInput.addEventListener('input', () => {
    clearResult();
    updatePreview();
});
downloadForm.addEventListener('reset', () => {
    urlInput.value = '';
    clearResult();
    updatePreview();
    urlInput.focus();
});
paste.onclick = async () => {
    urlInput.focus();
    try {
        const value = await navigator.clipboard.readText();
        if (urlInput.value || urlInput.readOnly) return;
        urlInput.value = value.trim();
        urlInput.dispatchEvent(new Event('input'));
    } catch {
        if (!urlInput.value) helper.textContent = 'Paste the link directly into the field.';
    }
};

downloadForm.addEventListener('submit', event => {
    event.preventDefault();
    if (submitButton.disabled) return;
    updatePreview();
    if (!currentId) {
        helper.textContent = 'Enter a valid YouTube video link.';
        helper.classList.add('error');
        urlInput.setAttribute('aria-invalid', 'true');
        urlInput.focus();
        return;
    }
    clearResult();
    qualityModal.showModal();
    qualityModal.querySelector('.quality-btn').focus();
});

document.querySelector('#help').onclick = () => document.querySelector('#instructions').showModal();
const theme = document.querySelector('#theme');
theme.onclick = () => {
    theme.setAttribute('aria-pressed', document.documentElement.classList.toggle('dark'));
};
for (const dialog of document.querySelectorAll('dialog')) {
    const close = dialog.querySelector('.modal-close');
    if (close) close.onclick = () => dialog.close();
    dialog.addEventListener('click', event => {
        if (event.target !== dialog) return;
        const box = dialog.getBoundingClientRect();
        if (event.clientX < box.left || event.clientX > box.right ||
            event.clientY < box.top || event.clientY > box.bottom) dialog.close();
    });
}
for (const button of qualityModal.querySelectorAll('[data-quality]')) {
    button.addEventListener('click', () => downloadVideo(button.dataset.quality));
}

function report(message, percent) {
    const known = Number.isFinite(percent) && percent >= 0 && percent <= 100;
    progress.hidden = !known;
    if (known) progress.value = percent;
    const label = known ? ' · ' + Math.floor(percent * 10) / 10 + '%' : '';
    helper.textContent = message + label + ' — keep this tab open.';
}

function offer(label, action) {
    recovery.textContent = label;
    recovery.onclick = action;
    recovery.hidden = false;
}

async function run(prepare, fallback, selection) {
    if (submitButton.disabled) return;
    clearResult();
    submitButton.disabled = reset.disabled = urlInput.readOnly = true;
    historyList.setBusy(true);
    document.body.classList.add('preparing');
    buttonLabel.textContent = 'Preparing…';
    report('Checking available formats');
    try {
        const file = await prepare();
        file.save();
        const size = validSize(file.sizeBytes) ? 'Actual size ' + displaySize(file.sizeBytes) + '. ' : '';
        helper.textContent = size + 'Download requested. Check your browser’s downloads.';
        if (file.refresh) {
            offer('Get a fresh download link', () => run(file.refresh, null, selection));
        }
        historyList.record({
            ...selection, startedAt: Date.now(), sizeBytes: file.sizeBytes,
            title: metadata.title || videoTitle(file.title),
            thumbnail: cover.querySelector('img.loaded')?.src || metadata.thumbnail ||
                thumbnailUrl(file.thumbnail, videoId(selection.url))
        });
    } catch (error) {
        helper.classList.add('error');
        helper.textContent = error instanceof providers.ConversionError
            ? error.message : 'Could not prepare your download. Please try later.';
        if (error.fallback && fallback) {
            offer('Try StreamVault’s backup server', () => run(fallback, null, selection));
        }
    } finally {
        progress.hidden = true;
        submitButton.disabled = reset.disabled = urlInput.readOnly = false;
        historyList.setBusy(false);
        document.body.classList.remove('preparing');
        buttonLabel.textContent = 'Download';
    }
}

function downloadVideo(quality) {
    qualityModal.close();
    const source = urlInput.value.trim();
    const id = videoId(source);
    if (!id || !['480p', '720p', '1080p', 'mp3'].includes(quality)) return;
    const url = watchUrl(id);
    const fallback = primary === providers.ytdlp ? null : () => providers.ytdlp(url, quality, report);
    return run(() => primary(url, quality, report), fallback, {url: sourceUrl(source), quality});
}

updatePreview();
