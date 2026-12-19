function downloadHistory(redownload) {
    const key = 'streamvault.history.v1';
    const list = document.querySelector('#entries');
    const template = document.querySelector('#entry');
    const empty = document.querySelector('#empty');
    const clear = document.querySelector('#clear');
    const confirm = document.querySelector('#confirm-clear');
    const note = document.querySelector('#storage-note');
    const dateFormat = new Intl.DateTimeFormat(undefined, {dateStyle: 'medium', timeStyle: 'short'});
    let entries = [];
    let memoryOnly = false;
    let busy = false;

    // Reconstruct the allowlist even on reads. Never serialize provider objects.
    function clean(item) {
        const url = sourceUrl(item?.url);
        if (!url || !['480p', '720p', '1080p', 'mp3'].includes(item.quality) ||
            !Number.isSafeInteger(item.startedAt) || item.startedAt <= 0 || item.startedAt > 8640000000000000) {
            return null;
        }
        const title = videoTitle(item.title);
        const entry = {
            url, title: /https?:\/\/|token=/i.test(title) ? '' : title,
            thumbnail: thumbnailUrl(item.thumbnail, videoId(url)),
            quality: item.quality, format: item.quality === 'mp3' ? 'MP3' : 'MP4',
            startedAt: item.startedAt
        };
        if (validSize(item.sizeBytes)) entry.sizeBytes = item.sizeBytes;
        return entry;
    }

    function read() {
        if (memoryOnly) return;
        try {
            const data = JSON.parse(localStorage.getItem(key) || '[]');
            entries = Array.isArray(data) ? data.slice(0, 50).map(clean).filter(Boolean) : [];
        } catch (error) {
            if (error instanceof SyntaxError) entries = [];
            else memoryOnly = true;
        }
    }

    function save() {
        try {
            if (entries.length) localStorage.setItem(key, JSON.stringify(entries));
            else localStorage.removeItem(key);
            memoryOnly = false;
        } catch {
            memoryOnly = true;
        }
        render();
    }

    function setBusy(value) {
        busy = value;
        for (const button of list.querySelectorAll('.again')) button.disabled = value;
    }

    function render() {
        empty.hidden = Boolean(entries.length);
        clear.hidden = !entries.length;
        note.textContent = memoryOnly ? 'Storage unavailable. Changes only apply to this tab.' : '';
        document.getElementById('history-count').textContent = entries.length || '';
        const rows = document.createDocumentFragment();
        for (const entry of entries) {
            const row = template.content.firstElementChild.cloneNode(true);
            const link = row.querySelector('a');
            link.textContent = entry.title || 'YouTube video · ' + videoId(entry.url);
            link.title = link.textContent;
            link.href = entry.url;
            if (entry.thumbnail) showCover(row.querySelector('.cover'), videoId(entry.url), entry.thumbnail, true);
            row.querySelector('.file-type').textContent = entry.format;
            const attributes = [entry.format === 'MP4' ? entry.quality : '', entry.sizeBytes ? displaySize(entry.sizeBytes) : ''];
            row.querySelector('.attributes').textContent = attributes.filter(Boolean).join(' · ');
            const time = row.querySelector('time');
            time.dateTime = new Date(entry.startedAt).toISOString();
            time.textContent = dateFormat.format(entry.startedAt);
            const again = row.querySelector('.again');
            again.disabled = busy;
            again.onclick = () => redownload(entry);
            row.querySelector('.remove').onclick = () => {
                entries = entries.filter(other => other !== entry);
                save();
            };
            rows.append(row);
        }
        list.replaceChildren(rows);
    }

    clear.onclick = () => {
        confirm.returnValue = '';
        confirm.showModal();
    };
    confirm.onclose = () => {
        if (confirm.returnValue === 'clear') {
            entries = [];
            save();
        }
    };
    window.addEventListener('storage', event => {
        if (event.key === key || event.key === null) {
            read();
            render();
        }
    });
    read();
    render();
    return {
        setBusy,
        record(item) {
            const entry = clean(item);
            if (!entry) return;
            read();
            entries.unshift(entry);
            entries.length = Math.min(50, entries.length);
            save();
        }
    };
}
