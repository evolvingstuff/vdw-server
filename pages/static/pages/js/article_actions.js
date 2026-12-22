(() => {
    const tools = document.querySelector('article > .article-actions');
    if (!tools) return;

    const {url, title, created, updated} = tools.dataset;
    const dialog = document.querySelector('article > .article-share');
    const field = dialog.querySelector('textarea');
    const copyLink = dialog.querySelector('[data-copy-link]');
    dialog.querySelector('[data-close]').addEventListener('click', () => dialog.close());
    const email = dialog.querySelector('a');
    email.href = 'mailto:?subject=' + encodeURIComponent(title.replace(/[\r\n]+/g, ' ')) +
        '&body=' + encodeURIComponent(url);

    function copyCitation() {
        const revision = updated && updated !== created ? ', updated ' + updated : '';
        const dates = ' Created ' + created + revision + '.';
        const heading = document.createElement('strong');
        heading.textContent = '“' + title + '”';
        const link = document.createElement('a');
        link.href = url;
        link.textContent = url;
        const citation = document.createElement('div');
        citation.append(heading, dates, document.createElement('br'), link);
        return copy(heading.textContent + dates + '\n' + url, citation.innerHTML);
    }

    function showDialog(text, manual = false) {
        const citing = text !== url;
        dialog.querySelector('h2').textContent = citing ? 'Cite this page' : 'Share this page';
        dialog.querySelector('label').textContent = citing ? 'VitaminDWiki page citation' : 'Page link';
        dialog.querySelector('[role=status]').textContent = manual ? 'Select and copy the text above.' : '';
        field.value = text;
        field.rows = citing ? 7 : 3;
        copyLink.hidden = manual;
        email.hidden = citing;
        if (!dialog.open) dialog.showModal();
        // Leave a selectable copy even when clipboard access is denied.
        field.focus();
        field.select();
    }

    let feedbackTimer;
    async function writeClipboard(text, html) {
        if (html && window.ClipboardItem && navigator.clipboard?.write) {
            try {
                await navigator.clipboard.write([new ClipboardItem({
                    'text/plain': new Blob([text], {type: 'text/plain'}),
                    'text/html': new Blob([html], {type: 'text/html'}),
                })]);
                return;
            } catch {
                // Some browsers allow plain text but reject formatted clipboard writes.
            }
        }
        await navigator.clipboard.writeText(text);
    }

    async function copy(text, html) {
        try {
            await writeClipboard(text, html);
        } catch {
            showDialog(text, true);
            return;
        }
        if (text === url) {
            dialog.querySelector('[role=status]').textContent = 'Link copied';
            return;
        }
        const status = tools.querySelector('[role=status]');
        status.textContent = 'Citation copied';
        tools.dispatchEvent(new Event('vdw:citation-copied'));
        clearTimeout(feedbackTimer);
        feedbackTimer = setTimeout(() => { status.textContent = ''; }, 3000);
    }

    tools.querySelector('[data-share]').addEventListener('click', async () => {
        if (navigator.share) {
            try {
                await navigator.share({title, url});
                return;
            } catch (error) {
                if (error.name === 'AbortError') return;
            }
        }
        showDialog(url);
    });
    copyLink.addEventListener('click', () => copy(url));
    tools.querySelector('[data-cite]').addEventListener('click', copyCitation);
    tools.querySelector('[data-print]').addEventListener('click', () => window.print());
    tools.hidden = false;
})();
