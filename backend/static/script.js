const downloadForm = document.querySelector('.download-form');
const urlInput = document.getElementById('url-input');
const qualityModal = document.getElementById('quality-modal');
const submitButton = document.getElementById('submit-button');
const localMode = document.getElementById('local-mode');
const localSteps = document.getElementById('local-steps');
const command = document.getElementById('local-command');
const copyStatus = document.getElementById('copy-status');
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

function updateMode() {
    localSteps.hidden = true;
    command.textContent = copyStatus.textContent = '';
    document.getElementById('demo-info').hidden = localMode.checked;
    helper.textContent = localMode.checked ? 'Choose a quality to generate a local command. No link is submitted.' : hint;
    submitButton.textContent = localMode.checked ? 'Choose quality' : publicLabel;
}

updateMode();
downloadForm.addEventListener('input', updateMode);
downloadForm.addEventListener('reset', () => queueMicrotask(updateMode));
document.getElementById('copy-command').addEventListener('click', async () => {
    const text = command.textContent;
    if (!text) return;
    try {
        await navigator.clipboard.writeText(text);
        if (command.textContent === text) copyStatus.textContent = 'Copied.';
    } catch {
        if (command.textContent === text) copyStatus.textContent = 'Select and copy the command above.';
    }
});

downloadForm.addEventListener('submit', (event) => {
    event.preventDefault();
    if (submitButton.disabled) return;
    if (!videoId(urlInput.value.trim())) {
        helper.textContent = 'Enter a valid YouTube video link.';
        urlInput.focus();
        return;
    }
    const demo = !localMode.checked && videoId(urlInput.value.trim()) === demoId;
    document.getElementById('quality-title').textContent = localMode.checked
        ? 'Choose local quality' : 'Select Download Quality';
    document.getElementById('demo-source').hidden = !demo;
    document.getElementById('quality-hint').hidden = demo;
    qualityModal.style.display = 'flex';
    qualityModal.querySelector('.quality-btn').focus();
});

function useDemo() {
    if (submitButton.disabled) return;
    urlInput.value = 'https://www.youtube.com/watch?v=' + demoId;
    helper.textContent = 'Demo selected. The file comes from Blender’s original release.';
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

async function postJSON(path, data) {
    const response = await fetch(path, {
        method: 'POST',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(data),
        cache: 'no-store',
        credentials: 'omit'
    });
    const result = await response.json();
    if (!response.ok) {
        helper.textContent = result.message || 'Could not prepare the file. Please try again later.';
        return null;
    }
    return result;
}

function saveFile(token) {
    // Use the browser download manager without buffering the video in JavaScript.
    const form = document.createElement('form');
    form.method = 'POST';
    form.action = '/jobs/file';
    const input = document.createElement('input');
    input.type = 'hidden';
    input.name = 'token';
    input.value = token;
    form.append(input);
    document.body.append(form);
    form.submit();
    form.remove();
}

async function downloadVideo(quality) {
    closeQualityModal();
    const id = videoId(urlInput.value.trim());
    if (submitButton.disabled || !id || !['480p', '720p', '1080p', 'audio'].includes(quality)) return;
    const url = 'https://youtu.be/' + id;
    if (localMode.checked) {
        // Never interpolate the original URL or submit a local job to Flask.
        command.textContent = 'python companion.py "' + url + '" ' + quality;
        copyStatus.textContent = '';
        localSteps.hidden = false;
        document.getElementById('local-title').focus();
        return;
    }
    const label = submitButton.textContent;
    const reset = downloadForm.querySelector('[type=reset]');
    submitButton.disabled = localMode.disabled = reset.disabled = urlInput.readOnly = true;
    submitButton.textContent = 'Preparing…';
    helper.textContent = 'Checking available formats… Keep this tab open.';
    try {
        const job = await postJSON('/jobs', {url, quality});
        if (!job) return;
        const deadline = Date.now() + 16 * 60 * 1000;
        while (Date.now() < deadline) {
            await new Promise(resolve => setTimeout(resolve, 1300));
            const status = await postJSON('/jobs/status', {token: job.token});
            if (!status) return;
            if (status.state === 'ready') {
                saveFile(job.token);
                helper.textContent = 'File ready. Check your browser’s downloads.';
                return;
            }
            helper.textContent = status.message + ' Keep this tab open.';
        }
        helper.textContent = 'Preparation took too long. Try a shorter video.';
    } catch {
        helper.textContent = 'Lost contact with StreamVault. Check your connection and try later.';
    } finally {
        submitButton.disabled = localMode.disabled = reset.disabled = urlInput.readOnly = false;
        submitButton.textContent = label;
    }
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
