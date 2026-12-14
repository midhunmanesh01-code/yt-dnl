const downloadForm = document.querySelector('.download-form');
const urlInput = document.getElementById('url-input');
const qualityModal = document.getElementById('quality-modal');
const localMode = document.getElementById('local-mode');
const localSteps = document.getElementById('local-steps');
const command = document.getElementById('local-command');
const copyStatus = document.getElementById('copy-status');
const submitButton = document.getElementById('submit-button');
const helper = document.getElementById('helper-text');
const hint = helper.textContent;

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

function clearSteps() {
    localSteps.hidden = true;
    command.textContent = '';
    copyStatus.textContent = '';
    helper.textContent = hint;
    submitButton.textContent = localMode.checked ? 'Choose quality' : 'Download YT Video';
}

downloadForm.addEventListener('input', clearSteps);
downloadForm.addEventListener('reset', () => queueMicrotask(clearSteps));
downloadForm.addEventListener('submit', (event) => {
    event.preventDefault();
    if (!videoId(urlInput.value.trim())) {
        helper.textContent = 'Enter a valid YouTube video link.';
        urlInput.focus();
        return;
    }
    qualityModal.style.display = 'flex';
    qualityModal.querySelector('.quality-btn').focus();
});

function closeQualityModal() {
    qualityModal.style.display = 'none';
    submitButton.focus();
}

function downloadVideo(quality) {
    closeQualityModal();
    const id = videoId(urlInput.value.trim());
    if (!id || !['480p', '720p', '1080p', 'audio'].includes(quality)) return;
    // Only the validated, fixed-length ID and allowlisted quality reach the command.
    const url = 'https://youtu.be/' + id;
    if (localMode.checked) {
        command.textContent = 'python companion.py "' + url + '" ' + quality;
        copyStatus.textContent = '';
        localSteps.hidden = false;
        document.getElementById('local-title').focus();
        return;
    }
    window.open('/download?' + new URLSearchParams({url, quality}), '_blank', 'noopener,noreferrer');
}

document.getElementById('copy-command').addEventListener('click', async () => {
    try {
        await navigator.clipboard.writeText(command.textContent);
        copyStatus.textContent = 'Command copied.';
    } catch {
        copyStatus.textContent = 'Select and copy the command above.';
    }
});

qualityModal.addEventListener('click', (event) => {
    if (event.target === qualityModal) closeQualityModal();
});
qualityModal.addEventListener('keydown', (event) => {
    if (event.key === 'Escape') closeQualityModal();
    if (event.key !== 'Tab') return;
    const buttons = qualityModal.querySelectorAll('button');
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
