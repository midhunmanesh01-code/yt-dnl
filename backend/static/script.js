const downloadForm = document.querySelector('.download-form');
const urlInput = document.getElementById('url-input');
const qualityModal = document.getElementById('quality-modal');
const submitButton = document.getElementById('submit-button');
const recovery = document.getElementById('recovery');
const progress = document.getElementById('conversion-progress');
const primary = providers[downloadForm.dataset.provider];
const reset = downloadForm.querySelector('[type=reset]');
const publicLabel = submitButton.textContent;
const helper = document.getElementById('helper-text');
const hint = helper.textContent;
const demoId = 'HOfdboHvshg';

function videoId(value) {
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

function clearResult() {
    recovery.hidden = progress.hidden = true;
    recovery.onclick = null;
    helper.textContent = hint;
}

downloadForm.addEventListener('input', clearResult);
downloadForm.addEventListener('reset', clearResult);
downloadForm.addEventListener('submit', (event) => {
    event.preventDefault();
    if (submitButton.disabled) return;
    if (!videoId(urlInput.value.trim())) {
        helper.textContent = 'Enter a valid YouTube video link.';
        urlInput.focus();
        return;
    }
    const demo = videoId(urlInput.value.trim()) === demoId;
    clearResult();
    document.getElementById('demo-source').hidden = !demo;
    document.getElementById('quality-hint').hidden = demo;
    qualityModal.style.display = 'flex';
    qualityModal.querySelector('.quality-btn').focus();
});

function useDemo() {
    if (submitButton.disabled) return;
    urlInput.value = 'https://www.youtube.com/watch?v=' + demoId;
    helper.textContent = 'Sintel trailer selected.';
    downloadForm.requestSubmit();
}

document.getElementById('demo-link').addEventListener('click', event => {
    event.preventDefault();
    useDemo();
});
if (new URLSearchParams(location.search).get('demo') === 'sintel') useDemo();

function closeQualityModal() {
    qualityModal.style.display = 'none';
    submitButton.focus();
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

async function run(prepare, fallback) {
    if (submitButton.disabled) return;
    clearResult();
    submitButton.disabled = reset.disabled = urlInput.readOnly = true;
    submitButton.textContent = 'Preparing…';
    report('Checking available formats');
    try {
        const file = await prepare();
        file.save();
        helper.textContent = 'File ready. Check your browser’s downloads.';
        if (file.refresh) {
            offer('Get a fresh download link', () => run(file.refresh));
        }
    } catch (error) {
        helper.textContent = error instanceof providers.ConversionError
            ? error.message : 'Could not prepare your download. Please try later.';
        if (error.fallback && fallback) {
            offer('Try StreamVault’s backup server', () => run(fallback));
        }
    } finally {
        progress.hidden = true;
        submitButton.disabled = reset.disabled = urlInput.readOnly = false;
        submitButton.textContent = publicLabel;
    }
}

function downloadVideo(quality) {
    closeQualityModal();
    const id = videoId(urlInput.value.trim());
    if (!id || !['480p', '720p', '1080p', 'mp3'].includes(quality)) return;
    const url = 'https://www.youtube.com/watch?v=' + id;
    const fallback = primary === providers.ytdlp ? null : () => providers.ytdlp(url, quality, report);
    return run(() => primary(url, quality, report), fallback);
}

qualityModal.addEventListener('click', (event) => {
    if (event.target === qualityModal) closeQualityModal();
});
qualityModal.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeQualityModal();
    if (event.key !== 'Tab') return;
    const buttons = qualityModal.querySelectorAll('button, :not([hidden]) > a[href]');
    const first = buttons[0];
    const last = buttons[buttons.length - 1];
    if (event.shiftKey && event.target === first) {
        event.preventDefault();
        last.focus();
    } else if (!event.shiftKey && event.target === last) {
        event.preventDefault();
        first.focus();
    }
});
