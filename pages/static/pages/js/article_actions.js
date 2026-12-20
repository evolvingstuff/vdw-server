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

    function citation() {
        const today = new Intl.DateTimeFormat('en-US', {dateStyle: 'long'}).format(new Date());
        const revision = updated && updated !== created ? ' Updated ' + updated + '.' : '';
        return '“' + title + '” VitaminDWiki. Created ' + created + '.' + revision +
            ' Accessed ' + today + '. ' + url;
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
    async function copy(text) {
        try {
            await navigator.clipboard.writeText(text);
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
    tools.querySelector('[data-cite]').addEventListener('click', () => copy(citation()));
    tools.querySelector('[data-print]').addEventListener('click', () => window.print());
    tools.hidden = false;
})();
