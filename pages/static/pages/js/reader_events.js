// Count deliberate actions in published content. Never pass the link text,
// destination, clipboard contents, or search query as a custom event property.
(() => {
    const body = document.querySelector('article > .markdown-content');
    if (!body) return;
    const tools = document.querySelector('article > .article-actions');

    // Recognize records and articles, not publisher homepages or search results.
    const records = new Map([
        ['doi.org', /^\/10\.\d{4,9}\/\S+/i],
        ['dx.doi.org', /^\/10\.\d{4,9}\/\S+/i],
        ['pubmed.ncbi.nlm.nih.gov', /^\/\d+\/?$/],
        ['pmc.ncbi.nlm.nih.gov', /^\/articles\/PMC\d+(?:\/|$)/i],
        ['www.ncbi.nlm.nih.gov', /^\/(?:pubmed\/\d+|pmc\/articles\/PMC\d+)(?:\/|$)/i],
        ['clinicaltrials.gov', /^\/(?:study|(?:ct2\/)?show)\/NCT\d+(?:\/|$)/i],
        ['www.sciencedirect.com', /^\/science\/article\/(?:abs\/)?pii\/\w+/],
        ['www.nature.com', /^\/articles\/[^/]+/],
        ['link.springer.com', /^\/article\/10\./],
        ['www.frontiersin.org', /^\/(?:journals\/[^/]+\/)?articles\/10\./],
        ['www.mdpi.com', /^\/\d{4}-[\dX]{4}\/\d+\//i],
        ['onlinelibrary.wiley.com', /^\/doi\/(?:full\/|abs\/)?10\./],
        ['jamanetwork.com', /^\/journals\/[^/]+\/fullarticle\/\d+/],
    ]);

    function record(name) {
        try {
            // Preserve the site's existing bounce definition across this release.
            window.plausible?.(name, {interactive: false});
        } catch {
            // A blocked tracker must never interfere with navigation or copying.
        }
    }

    function follow(event) {
        if (event.defaultPrevented || event.button !== (event.type === 'auxclick' ? 1 : 0)) return;
        const link = event.target.closest('a[href]');
        if (!link || link.hasAttribute('download') || !/^https?:$/.test(link.protocol)) return;
        const {hostname, pathname} = link;
        if (hostname === location.hostname || hostname === 'vitamindwiki.com' || hostname === 'www.vitamindwiki.com') {
            // Tools are present on articles only. Exclude self-links, directories and previews.
            const match = /^\/pages\/([\w-]+)\/?$/.exec(pathname);
            if (tools && match && match[1] !== 'recent' && pathname.replace(/\/?$/, '/') !== location.pathname) {
                record('Article link clicked');
            }
        } else if (records.get(hostname)?.test(pathname)) {
            record('Research link clicked');
        } else if (hostname === 'hlahore.substack.com') {
            record('Newsletter link clicked');
        }
    }

    body.addEventListener('click', follow);
    body.addEventListener('auxclick', follow);
    tools?.addEventListener('vdw:citation-copied', () => record('Citation copied'));
})();
