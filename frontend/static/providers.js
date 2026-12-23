// Both adapters return an action that hands the file to the browser download manager.
// Job IDs, claim tokens and signed links stay in this tab's memory.
const providers = (() => {
    const origin = 'https://save.brianrianrehan.com';
    const backend = document.querySelector('.download-form').dataset.backend || '';
    const api = origin + '/api/v1/download';
    const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
    let retryAt = 0;
    let infoRetryAt = 0;
    let wakeRequest;
    let waking = false;

    // One anonymous probe per static page. Only an explicit backup waits for it.
    function wake() {
        if (!backend || wakeRequest) return;
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 90000);
        waking = true;
        wakeRequest = fetch(backend + '/healthz', {
            cache: 'no-store', credentials: 'omit', redirect: 'error',
            referrerPolicy: 'no-referrer', signal: controller.signal
        }).catch(() => {
            // Even if the probe fails, the user can still request a job.
        }).finally(() => {
            clearTimeout(timeout);
            waking = false;
        });
    }

    class ConversionError extends Error {
        constructor(message, fallback = false) {
            super(message);
            this.fallback = fallback;
        }
    }

    function limitError() {
        const seconds = Math.ceil((retryAt - Date.now()) / 1000);
        return new ConversionError('Request limit reached. Try again ' +
            (seconds > 0 ? 'in ' + seconds + ' seconds.' : 'later.'));
    }

    function expired() {
        return new ConversionError('This file has expired. Choose a format to prepare a new download.');
    }

    function failure(response, data, external, metadata) {
        const status = response.status;
        if (!external) {
            return new ConversionError(data?.message || 'StreamVault is unavailable. Please try later.');
        }
        if (status === 429) {
            const delay = response.headers.get('Retry-After') || data?.retryAfterSeconds;
            const until = /^\d+$/.test(delay) ? Date.now() + Number(delay) * 1000 : Date.parse(delay);
            if (metadata) {
                infoRetryAt = Number.isFinite(until) ? until : Date.now() + 60000;
                return new ConversionError('Preview temporarily unavailable.');
            }
            retryAt = Number.isFinite(until) ? until : 0;
            return limitError();
        }
        if (status === 410) return expired();
        if (status === 409) return new ConversionError('This video is already queued. Wait before trying again.');
        if (status === 401 || status === 403) {
            return new ConversionError('Access or conversion was denied. Check that the video is public and available.');
        }
        if (status === 404) return new ConversionError('The video or download is no longer available. Check the link.');
        // Some format failures arrive as HTTP 500. Never display upstream error text.
        if (status === 500 && typeof data?.error === 'string' &&
            /^No compatible format is available\b/i.test(data.error)) {
            return new ConversionError('StreamVault could not find a compatible format. Try another quality or MP3.', true);
        }
        if (status === 504 || status === 408) {
            return new ConversionError('StreamVault timed out. Your file may still be processing.', true);
        }
        if (status >= 500) {
            return new ConversionError('StreamVault downloads are temporarily unavailable. Please try again later.', true);
        }
        return new ConversionError('This video or format cannot be processed. Check the link or try another format.');
    }

    async function request(path, body, external = true, previewController = null) {
        const controller = previewController || new AbortController();
        const startingBackup = !external && backend && path === '/jobs';
        const timeout = previewController ? 18000 : startingBackup ? 90000 : 30000;
        const timer = setTimeout(() => controller.abort(), timeout);
        try {
            const response = await fetch(external ? path : backend + path, {
                method: body ? 'POST' : 'GET',
                headers: body ? {'Content-Type': 'application/json'} : {},
                body: body ? JSON.stringify(body) : undefined,
                signal: controller.signal, cache: 'no-store', credentials: 'omit',
                referrerPolicy: 'no-referrer', redirect: 'error'
            });
            let data;
            try {
                data = await response.json();
            } catch (error) {
                if (error.name !== 'SyntaxError') throw error;
            }
            if (!response.ok) throw failure(response, data, external, previewController);
            if (!data || (external && (!data.success || !data.data))) {
                throw new ConversionError('The conversion service returned an invalid response. Try again later.');
            }
            return external ? data.data : data;
        } catch (error) {
            if (error instanceof ConversionError) throw error;
            throw new ConversionError(controller.signal.aborted
                ? 'StreamVault timed out. Your file may still be processing.'
                : 'StreamVault lost the connection. Check your network and try again.', external);
        } finally {
            clearTimeout(timer);
        }
    }

    async function info(url, controller) {
        // Only retry a fast connection/server failure. Slow extractions may
        // still be running upstream. Never retry a denial, cooldown or abort.
        const start = performance.now();
        const fetchInfo = () => {
            if (controller.signal.aborted) throw new DOMException('Canceled', 'AbortError');
            if (Math.max(infoRetryAt, retryAt) > Date.now()) throw limitError();
            return request(origin + '/api/v1/info', {url}, true, controller);
        };
        try {
            return await fetchInfo();
        } catch (error) {
            if (!error.fallback || controller.signal.aborted || performance.now() - start > 4000) throw error;
            await wait(400);
            return fetchInfo();
        }
    }

    async function direct(url, quality, report) {
        if (retryAt > Date.now()) throw limitError();
        const format = quality === 'mp3' ? {format: 'audio', outputFormat: 'mp3'}
            : {format: 'video', quality, outputFormat: 'mp4'};
        const job = await request(api + '?wait=false', {url, ...format});
        const id = job.downloadId;
        if (typeof id !== 'string' || !/^[a-zA-Z0-9_-]{1,128}$/.test(id)) {
            throw new ConversionError('StreamVault could not start this download. Please try again later.');
        }
        const status = () => request(api + '/' + id);

        function ready(file) {
            if (file.status !== 'completed' || file.fileAvailable === false ||
                Date.parse(file.expiresAt) <= Date.now()) throw expired();
            let link;
            try {
                link = new URL(file.downloadUrl);
            } catch {
                throw expired();
            }
            if (link.origin !== origin || link.username || link.password ||
                link.pathname !== '/api/download/' + id + '/file' || !link.searchParams.get('token')) {
                throw new ConversionError('StreamVault blocked an invalid download link.');
            }
            return {
                sizeBytes: file.sizeBytes,
                title: file.title || job.title,
                thumbnail: file.thumbnail || job.thumbnail,
                save() {
                    const a = document.createElement('a');
                    a.href = link.href;
                    a.rel = 'noreferrer noopener';
                    a.download = '';
                    document.body.append(a);
                    a.click();
                    a.remove();
                },
                // Ask for a fresh signed URL without starting another conversion.
                refresh: async () => {
                    if (retryAt > Date.now()) throw limitError();
                    return ready(await status());
                }
            };
        }

        const deadline = Date.now() + 15 * 60 * 1000;
        let file = job;
        while (Date.now() < deadline) {
            if (file.status === 'completed') return ready(file);
            if (file.status === 'expired') throw expired();
            if (['failed', 'cancelled', 'canceled', 'error'].includes(file.status)) {
                throw new ConversionError('Conversion stopped. Check video access or choose another format.');
            }
            const queued = ['pending', 'queued', 'waiting'].includes(file.status);
            report(queued ? 'Queued for conversion' : 'Preparing your file', file.progress);
            await wait(3000);
            file = await status();
        }
        throw new ConversionError('Preparation timed out. The job may still be running. Try a shorter video later.');
    }

    async function ytdlp(url, quality, report) {
        wake();
        if (waking) {
            report('Waking up the backup server');
            await wakeRequest;
        }
        if (backend) report('Connecting to the backup server');
        const {token} = await request('/jobs', {url, quality}, false);
        const deadline = Date.now() + 16 * 60 * 1000;
        while (Date.now() < deadline) {
            await wait(1500);
            const job = await request('/jobs/status', {token}, false);
            if (job.state === 'ready') {
                return {sizeBytes: job.sizeBytes, save() {
                    const form = document.createElement('form');
                    form.method = 'POST';
                    form.action = backend + '/jobs/file';
                    const claim = document.createElement('input');
                    claim.type = 'hidden';
                    claim.name = 'token';
                    claim.value = token;
                    form.append(claim);
                    document.body.append(form);
                    form.submit();
                    form.remove();
                }};
            }
            report(job.message);
        }
        throw new ConversionError('StreamVault timed out. Try a shorter video later.');
    }

    return {direct, ytdlp, info, wake, ConversionError};
})();
