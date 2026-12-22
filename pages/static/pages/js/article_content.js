(function() {
    const urlCheckPattern = /(https?:\/\/[^\s<>'"]+)/;

    function shouldSkipNode(textNode) {
        const parent = textNode.parentElement;
        if (!parent) return true;
        if (parent.closest('a, script, style, textarea, code, pre')) return true;

        return !urlCheckPattern.test(textNode.nodeValue || '');
    }

    function linkifyTextNode(textNode) {
        const text = textNode.nodeValue;
        if (!text) return;

        const urlPattern = /(https?:\/\/[^\s<>'"]+)/g;
        const fragment = document.createDocumentFragment();
        let lastIndex = 0;
        let match;

        while ((match = urlPattern.exec(text)) !== null) {
            const matchText = match[0];
            const index = match.index;

            if (index > lastIndex) {
                fragment.appendChild(document.createTextNode(text.slice(lastIndex, index)));
            }

            let url = matchText;
            const trailingParts = [];

            while (/[.,!?;:]$/.test(url)) {
                trailingParts.unshift(url.slice(-1));
                url = url.slice(0, -1);
            }

            if (url.endsWith(')')) {
                const opens = (url.match(/\(/g) || []).length;
                const closes = (url.match(/\)/g) || []).length;
                if (closes > opens) {
                    trailingParts.unshift(')');
                    url = url.slice(0, -1);
                }
            }

            if (url.endsWith(']')) {
                const opens = (url.match(/\[/g) || []).length;
                const closes = (url.match(/\]/g) || []).length;
                if (closes > opens) {
                    trailingParts.unshift(']');
                    url = url.slice(0, -1);
                }
            }

            if (url.endsWith('}')) {
                const opens = (url.match(/\{/g) || []).length;
                const closes = (url.match(/\}/g) || []).length;
                if (closes > opens) {
                    trailingParts.unshift('}');
                    url = url.slice(0, -1);
                }
            }

            const anchor = document.createElement('a');
            anchor.href = url;
            anchor.textContent = url;
            fragment.appendChild(anchor);

            if (trailingParts.length) {
                fragment.appendChild(document.createTextNode(trailingParts.join('')));
            }

            lastIndex = index + matchText.length;
        }

        if (lastIndex < text.length) {
            fragment.appendChild(document.createTextNode(text.slice(lastIndex)));
        }

        if (textNode.parentNode) {
            textNode.parentNode.replaceChild(fragment, textNode);
        }
    }

    function linkifyUrls() {
        if (!document.body) return;

        const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
        const nodes = [];

        while (walker.nextNode()) {
            nodes.push(walker.currentNode);
        }

        nodes.forEach((node) => {
            if (!shouldSkipNode(node)) {
                linkifyTextNode(node);
            }
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', linkifyUrls);
    } else {
        linkifyUrls();
    }
})();

(function() {
    const legacyTikiCheckPattern = /\[\s*tiki-index\s*\.\s*php\?\s*page\s*_?\s*id\s*=\s*\d+\s*\]/i;
    const legacyTikiReplacePattern = /\[\s*tiki-index\s*\.\s*php\?\s*page\s*_?\s*id\s*=\s*(\d+)\s*\]/gi;

    function shouldSkipNode(textNode) {
        const parent = textNode.parentElement;
        if (!parent) return true;
        if (parent.closest('a, script, style, textarea, code, pre')) return true;
        return !legacyTikiCheckPattern.test(textNode.nodeValue || '');
    }

    function linkifyLegacyTikiTextNode(textNode) {
        const text = textNode.nodeValue;
        if (!text) return;

        legacyTikiReplacePattern.lastIndex = 0;

        const fragment = document.createDocumentFragment();
        let lastIndex = 0;
        let match;

        while ((match = legacyTikiReplacePattern.exec(text)) !== null) {
            const fullMatch = match[0];
            const pageId = match[1];
            const index = match.index;

            if (index > lastIndex) {
                fragment.appendChild(document.createTextNode(text.slice(lastIndex, index)));
            }

            const anchor = document.createElement('a');
            anchor.href = '/' + pageId;
            anchor.textContent = 'link';
            fragment.appendChild(anchor);

            lastIndex = index + fullMatch.length;
        }

        if (lastIndex < text.length) {
            fragment.appendChild(document.createTextNode(text.slice(lastIndex)));
        }

        if (textNode.parentNode) {
            textNode.parentNode.replaceChild(fragment, textNode);
        }
    }

    function linkifyLegacyTikiReferences() {
        const containers = document.querySelectorAll('.markdown-content');

        containers.forEach((container) => {
            const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
            const nodes = [];

            while (walker.nextNode()) {
                nodes.push(walker.currentNode);
            }

            nodes.forEach((node) => {
                if (!shouldSkipNode(node)) {
                    linkifyLegacyTikiTextNode(node);
                }
            });
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', linkifyLegacyTikiReferences);
    } else {
        linkifyLegacyTikiReferences();
    }
})();

(function() {
    const colorMarkerPattern = /#\s*f00\b/i;
    const highlightMarkerPattern = /~\s*hs\s*~/i;
    const strikeMarkerPattern = /~~/;
    const decoratedRctPattern = /[_*]\s*\d*\s*rct\s*[_*]/i;

    function normalizeSpaces(value) {
        return value.replace(/\s+/g, ' ').trim();
    }

    function shouldProcessAnchorText(text) {
        return (
            colorMarkerPattern.test(text) ||
            highlightMarkerPattern.test(text) ||
            strikeMarkerPattern.test(text) ||
            decoratedRctPattern.test(text)
        );
    }

    function extractRctLabel(rawText) {
        const normalized = normalizeSpaces(
            rawText
                .replace(/[~_*]+/g, ' ')
                .replace(/#\s*f00\s*:/gi, ' ')
        );

        const explicitMatch = normalized.match(/\b([0-9]+\s+)?rct\b/i);
        if (explicitMatch) {
            const count = (explicitMatch[1] || '').trim();
            return count ? count + ' RCT' : 'RCT';
        }
        return null;
    }

    function sanitizeLinkTitle(rawText) {
        let cleaned = rawText;
        cleaned = cleaned.replace(/#\s*f00\s*:/gi, ' ');
        cleaned = cleaned.replace(/~\s*hs\s*~/gi, ' ');
        cleaned = cleaned.replace(/[~_*]+/g, ' ');
        cleaned = cleaned.replace(/\b\d+\s+rct\b/gi, ' ');
        cleaned = cleaned.replace(/\brct\b/gi, ' ');
        cleaned = cleaned.replace(/&nbsp;/gi, ' ');

        cleaned = cleaned.replace(/^[\s,:;|./-]+/, ' ');
        cleaned = cleaned.replace(/[\s,:;|./-]+$/, ' ');
        return normalizeSpaces(cleaned);
    }

    function prependRctLabel(anchor, labelText) {
        const previousSibling = anchor.previousSibling;
        if (previousSibling && previousSibling.nodeType === Node.TEXT_NODE) {
            const previousText = normalizeSpaces(previousSibling.nodeValue || '');
            if (previousText.toUpperCase() === labelText.toUpperCase()) {
                return;
            }
        }

        const previousElement = anchor.previousElementSibling;
        if (previousElement) {
            const previousElementText = normalizeSpaces(previousElement.textContent || '');
            if (previousElement.classList.contains('legacy-rct-label')) {
                previousElement.textContent = labelText;
                return;
            }
            if (previousElementText.toUpperCase() === labelText.toUpperCase()) {
                return;
            }
        }

        const label = document.createElement('span');
        label.className = 'legacy-rct-label';
        label.textContent = labelText;
        anchor.parentNode.insertBefore(label, anchor);
        anchor.parentNode.insertBefore(document.createTextNode(' '), anchor);
    }

    function removeAnchor(anchor) {
        const parent = anchor.parentNode;
        if (!parent) return;
        parent.removeChild(anchor);
    }

    function fixMalformedLegacyRctLinks() {
        const anchors = document.querySelectorAll('.markdown-content a');
        anchors.forEach((anchor) => {
            if (anchor.querySelector('img')) return;

            const originalText = anchor.textContent || '';
            if (!shouldProcessAnchorText(originalText)) {
                return;
            }

            const labelText = extractRctLabel(originalText);
            const cleanTitle = sanitizeLinkTitle(originalText);

            if (labelText) {
                prependRctLabel(anchor, labelText);
            }

            if (!cleanTitle) {
                removeAnchor(anchor);
                return;
            }

            anchor.textContent = cleanTitle;
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', fixMalformedLegacyRctLinks);
    } else {
        fixMalformedLegacyRctLinks();
    }
})();

(function() {
    const legacyMacroPattern = /\{(?:FONT(?:\s*\([^}]*\))?|LIST\(\)|include|category|ANAME\(\)|ANAME)\}/gi;

    function normalizeSpaces(value) {
        return (value || '').replace(/\s+/g, ' ').trim();
    }

    function cleanLegacyTextArtifacts(text) {
        let cleaned = text;

        cleaned = cleaned.replace(legacyMacroPattern, ' ');
        cleaned = cleaned.replace(/\*\*/g, '');
        cleaned = cleaned.replace(/__+/g, '');
        cleaned = cleaned.replace(/\s\*:\s*/g, ': ');
        cleaned = cleaned.replace(/(^|\n)(\s*)\*(?=[A-Za-z0-9\[])/g, '$1$2');
        cleaned = cleaned.replace(/^(\s*)\*\s+/g, '$1');
        cleaned = cleaned.replace(/\s+\*\s*$/g, '');
        cleaned = cleaned.replace(/\s+\*(?=\s*---)/g, '');
        cleaned = cleaned.replace(/\s\*\s*\*(?=\s*\d)/g, ' ');
        cleaned = cleaned.replace(/\s+\*(?=\s*\d+\.)/g, ' ');
        cleaned = cleaned.replace(/\s\*(?=[A-Za-z0-9\[])/g, ' ');
        cleaned = cleaned.replace(/\s\*\s(?=[A-Za-z0-9\[])/g, ' ');
        cleaned = cleaned.replace(/([A-Za-z0-9\]])\*(?=\s|$)/g, '$1');
        cleaned = cleaned.replace(/\s*---\s*$/g, '');
        cleaned = cleaned.replace(/_+\s*$/g, '');
        cleaned = cleaned.replace(/[ \t]{2,}/g, ' ');

        return cleaned;
    }

    function shouldSkipNode(textNode) {
        const parent = textNode.parentElement;
        if (!parent) return true;
        if (parent.closest('script, style, textarea, code, pre')) return true;
        return false;
    }

    function splitOverflowHeadingContent(container) {
        const headings = container.querySelectorAll('h1, h2, h3, h4, h5, h6');

        headings.forEach((heading) => {
            const rawText = normalizeSpaces(heading.textContent || '');
            if (rawText.length < 120) return;

            const splitMatch = rawText.match(/\s(?:\*\s*)?(?:Highlights\s+)?(?:\*\s*)?1\.\s/i);
            if (!splitMatch) return;

            const splitIndex = splitMatch.index;
            if (splitIndex === undefined || splitIndex < 30) return;

            const titleText = cleanLegacyTextArtifacts(rawText.slice(0, splitIndex))
                .replace(/\s*[:\-|.,;]+$/g, '')
                .trim();
            if (!titleText) return;

            const overflowRaw = rawText.slice(splitIndex).trim();
            let overflowText = cleanLegacyTextArtifacts(overflowRaw)
                .replace(/^Highlights\s*/i, '')
                .trim();
            if (!overflowText) return;

            heading.textContent = titleText;

            const existingOverflow = heading.nextElementSibling;
            if (existingOverflow && existingOverflow.classList.contains('legacy-heading-overflow')) {
                existingOverflow.remove();
            }

            const listItemMatches = Array.from(
                overflowText.matchAll(/(?:^|\s)\d+\.\s+(.+?)(?=(?:\s\d+\.\s+)|$)/g)
            ).map((match) => normalizeSpaces(match[1] || '')).filter(Boolean);

            if (listItemMatches.length >= 2) {
                const list = document.createElement('ul');
                list.className = 'legacy-heading-overflow';
                listItemMatches.forEach((itemText) => {
                    const li = document.createElement('li');
                    li.textContent = itemText;
                    list.appendChild(li);
                });
                heading.insertAdjacentElement('afterend', list);
                return;
            }

            overflowText = overflowText.replace(/^\d+\.\s*/, '').trim();
            if (!overflowText) return;

            const paragraph = document.createElement('p');
            paragraph.className = 'legacy-heading-overflow';
            paragraph.textContent = overflowText;
            heading.insertAdjacentElement('afterend', paragraph);
        });
    }

    function cleanupLegacyMarkupArtifacts() {
        const containers = document.querySelectorAll('.markdown-content');

        containers.forEach((container) => {
            splitOverflowHeadingContent(container);
            normalizeLegacyHorizontalRules(container);
            normalizeLegacyBoxBlocks(container);
            if (window.VDWLegacyBoxRendering) {
                window.VDWLegacyBoxRendering.normalizeLegacyBoxElements(container);
            }

            const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
            const nodes = [];

            while (walker.nextNode()) {
                nodes.push(walker.currentNode);
            }

            nodes.forEach((node) => {
                if (shouldSkipNode(node)) return;

                const original = node.nodeValue || '';
                if (!original) return;

                const cleaned = cleanLegacyTextArtifacts(original);
                if (cleaned !== original) {
                    node.nodeValue = cleaned;
                }
            });

            normalizeInlineLinkSpacing(container);
        });

        document.documentElement.dataset.vdwLegacyCleanupDone = '1';
        document.dispatchEvent(new CustomEvent('vdw:legacy-cleanup-complete'));
    }

    function shouldInsertSpaceBetween(leftText, rightText) {
        const left = (leftText || '').trimEnd();
        const right = (rightText || '').trimStart();
        if (!left || !right) return false;

        const leftChar = left.slice(-1);
        const rightChar = right.charAt(0);
        const leftWordLike = /[A-Za-z0-9)\]%"']/.test(leftChar);
        const rightWordLike = /[A-Za-z0-9("'`]/.test(rightChar);
        return leftWordLike && rightWordLike;
    }

    function startsWithTightPunctuation(text) {
        return /^[\s]*[.,!?;:)\]]/.test(text || '');
    }

    function looksLikeCitationLink(anchorText) {
        const text = normalizeSpaces(anchorText || '');
        if (!text) return false;

        const hasDateCue = /\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)\b|\b(?:19|20)\d{2}\b/i.test(text);
        const hasTitleShape = /^[A-Z"'(]/.test(text) && /\s/.test(text);
        return hasDateCue || hasTitleShape || text.length >= 28;
    }

    function insertLineBreakBefore(node) {
        if (!node || !node.parentNode) return;
        const previous = node.previousSibling;
        if (previous && previous.nodeType === Node.ELEMENT_NODE && previous.tagName === 'BR') return;
        node.parentNode.insertBefore(document.createElement('br'), node);
    }

    function insertLineBreakAfter(node) {
        if (!node || !node.parentNode) return;
        const next = node.nextSibling;
        if (next && next.nodeType === Node.ELEMENT_NODE && next.tagName === 'BR') return;
        node.parentNode.insertBefore(document.createElement('br'), next);
    }

    function normalizeInlineLinkSpacing(container) {
        const anchors = container.querySelectorAll('a');

        anchors.forEach((anchor) => {
            if (anchor.querySelector('img')) return;

            const anchorText = normalizeSpaces(anchor.textContent || '');
            if (!anchorText) return;
            const citationLike = looksLikeCitationLink(anchorText);
            const boundaryNode = anchor.closest('em, i, strong, b, span') || anchor;
            const inHeading = Boolean(anchor.closest('h1, h2, h3, h4, h5, h6'));

            const previousSibling = boundaryNode.previousSibling;
            if (previousSibling && previousSibling.nodeType === Node.TEXT_NODE) {
                const previousText = previousSibling.nodeValue || '';
                if (!/\s$/.test(previousText) && shouldInsertSpaceBetween(previousText, anchorText)) {
                    if (citationLike && !inHeading) {
                        insertLineBreakBefore(boundaryNode);
                    } else {
                        boundaryNode.parentNode.insertBefore(document.createTextNode(' '), boundaryNode);
                    }
                }
            }
            if (boundaryNode.previousSibling && boundaryNode.previousSibling.nodeType === Node.ELEMENT_NODE) {
                const previousElementText = normalizeSpaces(boundaryNode.previousSibling.textContent || '');
                if (shouldInsertSpaceBetween(previousElementText, anchorText)) {
                    if (citationLike && !inHeading) {
                        insertLineBreakBefore(boundaryNode);
                    } else {
                        boundaryNode.parentNode.insertBefore(document.createTextNode(' '), boundaryNode);
                    }
                }
            }

            const nextSibling = anchor.nextSibling;
            if (nextSibling && nextSibling.nodeType === Node.TEXT_NODE) {
                const nextText = nextSibling.nodeValue || '';
                if (!/^\s/.test(nextText) && shouldInsertSpaceBetween(anchorText, nextText)) {
                    if (!startsWithTightPunctuation(nextText)) {
                        anchor.parentNode.insertBefore(document.createTextNode(' '), nextSibling);
                    }
                }
            }
            if (anchor.nextSibling && anchor.nextSibling.nodeType === Node.ELEMENT_NODE) {
                const nextElementText = normalizeSpaces(anchor.nextSibling.textContent || '');
                if (
                    nextElementText &&
                    !startsWithTightPunctuation(nextElementText) &&
                    shouldInsertSpaceBetween(anchorText, nextElementText)
                ) {
                    anchor.parentNode.insertBefore(document.createTextNode(' '), anchor.nextSibling);
                }
            }

            if (boundaryNode !== anchor) {
                const boundaryNextSibling = boundaryNode.nextSibling;
                if (boundaryNextSibling && boundaryNextSibling.nodeType === Node.TEXT_NODE) {
                    const boundaryNextText = boundaryNextSibling.nodeValue || '';
                    if (
                        !/^\s/.test(boundaryNextText) &&
                        !startsWithTightPunctuation(boundaryNextText) &&
                        shouldInsertSpaceBetween(anchorText, boundaryNextText)
                    ) {
                        boundaryNode.parentNode.insertBefore(document.createTextNode(' '), boundaryNextSibling);
                    }
                }

                if (boundaryNode.nextSibling && boundaryNode.nextSibling.nodeType === Node.ELEMENT_NODE) {
                    const boundaryNextElementText = normalizeSpaces(boundaryNode.nextSibling.textContent || '');
                    if (
                        boundaryNextElementText &&
                        !startsWithTightPunctuation(boundaryNextElementText) &&
                        shouldInsertSpaceBetween(anchorText, boundaryNextElementText)
                    ) {
                        boundaryNode.parentNode.insertBefore(document.createTextNode(' '), boundaryNode.nextSibling);
                    }
                }
            }
        });
    }

    function parseLegacyBoxConfig(rawMarkerText) {
        const openMatch = (rawMarkerText || '').match(/^\{BOX\((.*)\)\}$/i);
        if (!openMatch) return null;

        const configText = openMatch[1] || '';
        const titleMatch = configText.match(/title\s*=>\s*(.+?)(?=(?:\s+\w+\s*(?:=>|=)|,|$))/i);
        const backgroundMatch = configText.match(/bg\s*=>\s*["']?([^"',)\s]+)["']?/i);
        const widthMatch = configText.match(/width\s*=\s*["']?([^"')]+)["']?/i);

        function cleanValue(value) {
            return (value || '').trim().replace(/^["']|["']$/g, '');
        }

        return {
            title: cleanValue(titleMatch ? titleMatch[1] : ''),
            background: cleanValue(backgroundMatch ? backgroundMatch[1] : ''),
            width: cleanValue(widthMatch ? widthMatch[1] : ''),
        };
    }

    function isStandaloneTextMarker(element, pattern) {
        if (!element || element.children.length > 0) return false;
        return pattern.test(normalizeSpaces(element.textContent || ''));
    }

    function normalizeLegacyBoxBlocks(container) {
        const blockParents = [container, ...Array.from(container.querySelectorAll('blockquote, li, td, th, div'))];

        blockParents.forEach((parent) => {
            const children = Array.from(parent.children);
            for (let index = 0; index < children.length; index += 1) {
                const openMarker = children[index];
                const openText = normalizeSpaces(openMarker.textContent || '');
                const boxConfig = parseLegacyBoxConfig(openText);
                if (!boxConfig) continue;
                if (!isStandaloneTextMarker(openMarker, /^\{BOX\([^}]*\)\}$/i)) continue;

                let closeIndex = -1;
                for (let i = index + 1; i < children.length; i += 1) {
                    if (isStandaloneTextMarker(children[i], /^\{BOX\}$/i)) {
                        closeIndex = i;
                        break;
                    }
                }
                if (closeIndex === -1) continue;

                const wrapper = document.createElement('div');
                wrapper.className = 'legacy-box';
                if (boxConfig.background) wrapper.style.background = boxConfig.background;
                if (boxConfig.width) {
                    wrapper.style.width = boxConfig.width;
                    wrapper.style.maxWidth = '100%';
                }

                if (boxConfig.title) {
                    const title = document.createElement('div');
                    title.className = 'legacy-box-title';
                    title.textContent = boxConfig.title;
                    wrapper.appendChild(title);
                }

                openMarker.parentNode.insertBefore(wrapper, openMarker);

                for (let i = index + 1; i < closeIndex; i += 1) {
                    wrapper.appendChild(children[i]);
                }

                openMarker.remove();
                children[closeIndex].remove();
                break;
            }
        });
    }

    function normalizeLegacyHorizontalRules(container) {
        const candidates = container.querySelectorAll('p, div, li, blockquote');

        candidates.forEach((element) => {
            if (!element.parentNode) return;
            if (element.children.length > 0) return;

            const text = normalizeSpaces(element.textContent || '');
            if (text !== '--') return;

            const hr = document.createElement('hr');
            element.parentNode.replaceChild(hr, element);
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', cleanupLegacyMarkupArtifacts);
    } else {
        cleanupLegacyMarkupArtifacts();
    }
})();

(function() {
    function toAbsoluteUrl(url) {
        if (!url) return null;
        const parser = document.createElement('a');
        parser.href = url;
        return parser.href;
    }

    function mergeRelValues(existingRel) {
        const relValues = new Set((existingRel || '').split(/\s+/).filter(Boolean));
        relValues.add('noopener');
        relValues.add('noreferrer');
        return Array.from(relValues).join(' ');
    }

    function makeImagesOpenInNewTab() {
        const containers = document.querySelectorAll('.markdown-content');

        containers.forEach((container) => {
            const images = container.querySelectorAll('img');

            images.forEach((image) => {
                // The small copy is for inline reading. Keep the original for zoom and download.
                const responsive = image.hasAttribute('data-vdw-responsive');
                const source = responsive ? image.getAttribute('src') : image.currentSrc || image.getAttribute('src');
                if (!source) return;
                if (responsive) {
                    // An older cached page may refer to a retired static file.
                    const useOriginal = () => image.removeAttribute('srcset');
                    if (image.complete && !image.naturalWidth) useOriginal();
                    else image.addEventListener('error', useOriginal, { once: true });
                }

                const existingAnchor = image.closest('a');
                if (existingAnchor) {
                    const imageUrl = toAbsoluteUrl(source);
                    const linkUrl = toAbsoluteUrl(existingAnchor.getAttribute('href'));

                    if (imageUrl && linkUrl && imageUrl === linkUrl) {
                        existingAnchor.target = '_blank';
                        existingAnchor.rel = mergeRelValues(existingAnchor.getAttribute('rel'));
                    }
                    return;
                }

                const wrapper = document.createElement('a');
                wrapper.href = source;
                wrapper.target = '_blank';
                wrapper.rel = 'noopener noreferrer';
                image.parentNode.insertBefore(wrapper, image);
                wrapper.appendChild(image);
            });
        });
    }

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', makeImagesOpenInNewTab);
    } else {
        makeImagesOpenInNewTab();
    }
})();
