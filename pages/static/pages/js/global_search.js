(function() {
    const searchInput = document.getElementById('global-search-input');
    const dropdown = document.getElementById('search-dropdown');
    const loading = document.getElementById('search-loading');
    const resultsCount = document.getElementById('search-results-count');
    const results = document.getElementById('search-results');
    const displayMode = (dropdown?.dataset?.displayMode || 'full').toLowerCase();
    const isTitleOnlyMode = displayMode === 'title_only';

    const PAGE_SIZE = 50;
    const MAX_HITS = 1000;
    const LOAD_MORE_THRESHOLD_PX = 200;

    let searchTimeout;
    let currentHighlight = -1;
    let currentQuery = '';
    let currentOffset = 0;
    let totalHits = null;
    let hasMore = false;
    let isFetchingMore = false;
    let searchToken = 0;
    let pendingRequest;

    let restoreTargetOffset = null;
    let restoreTargetScroll = null;

    // Detect if this page load is from back/forward navigation
    const navEntries = (typeof performance !== 'undefined' && performance.getEntriesByType)
        ? performance.getEntriesByType('navigation')
        : [];
    const isBackNav = (navEntries && navEntries[0] && navEntries[0].type === 'back_forward') ||
        (performance && performance.navigation && performance.navigation.type === 2);

    function formatTotalHitsDisplay(count) {
        if (typeof count !== 'number') {
            return '';
        }
        if (count >= MAX_HITS) {
            return `${MAX_HITS}+`;
        }
        return String(count);
    }

    function setCount(count) {
        const display = formatTotalHitsDisplay(count);
        if (!display) {
            resultsCount.style.display = 'none';
            resultsCount.textContent = '';
            return;
        }
        resultsCount.textContent = `Found ${display} results`;
        resultsCount.style.display = 'block';
    }

    function showLoading(message = 'Searching...', clearResults = true) {
        loading.textContent = message;
        loading.style.display = 'block';
        if (clearResults) {
            results.innerHTML = '';
        }
        resultsCount.style.display = 'none';
        showDropdown();
    }

    function hideLoading() {
        loading.style.display = 'none';
        loading.textContent = 'Searching...';
    }

    function showNoResults() {
        resultsCount.textContent = 'No results found';
        resultsCount.style.display = 'block';
        showDropdown();
    }

    function showDropdown() {
        dropdown.classList.add('show');
        searchInput.setAttribute('aria-expanded', 'true');
    }

    function hideDropdown() {
        // Invalidate immediately, including the debounce window and Back restoration.
        clearTimeout(searchTimeout);
        searchToken++;
        pendingRequest?.abort();
        restoreTargetOffset = restoreTargetScroll = null;
        hasMore = isFetchingMore = false;
        currentOffset = dropdown.scrollTop = 0;
        hideLoading();
        dropdown.classList.remove('show');
        searchInput.setAttribute('aria-expanded', 'false');
        searchInput.removeAttribute('aria-activedescendant');
        results.replaceChildren();
        currentHighlight = -1;
    }

    function computeHasMore() {
        if (typeof totalHits === 'number') {
            return currentOffset < Math.min(totalHits, MAX_HITS);
        }
        return currentOffset < MAX_HITS;
    }

    // Only Meilisearch's emphasis markers are markup. Article text stays literal.
    function highlightedText(text) {
        const span = document.createElement('span');
        span.textContent = text;
        return span.innerHTML.replaceAll('&lt;em&gt;', '<em>').replaceAll('&lt;/em&gt;', '</em>');
    }

    function renderHits(hits, append = false) {
        if (!Array.isArray(hits) || hits.length === 0) {
            return;
        }

        const html = hits.map((hit, index) => {
            const title = hit._formatted?.title || hit.title || '';
            const snippetSource = hit._formatted?.content || hit.content || '';
            const snippetHtml = isTitleOnlyMode ? '' : `
    <div class="result-snippet">${highlightedText(snippetSource)}</div>`;

            return `<div class="search-result-item" role="option" aria-selected="false"
                id="global-hit-${currentOffset + index}" data-url="/pages/${encodeURIComponent(hit.slug)}/">
    <div class="result-title">${highlightedText(title)}</div>${snippetHtml}
</div>`;
        }).join('');

        if (append) {
            results.insertAdjacentHTML('beforeend', html);
        } else {
            results.innerHTML = html;
        }
    }

    function extractTotalHits(data) {
        if (data && typeof data.totalHits === 'number') {
            return data.totalHits;
        }
        if (data && typeof data.estimatedTotalHits === 'number') {
            return data.estimatedTotalHits;
        }
        if (data && typeof data.nbHits === 'number') {
            return data.nbHits;
        }
        return null;
    }

    function fetchPage(query, offset, { append = false, showSpinner = true, token } = {}) {
        const normalizedQuery = (query || '').trim();
        if (!normalizedQuery || normalizedQuery.length < 2) {
            hideDropdown();
            return Promise.resolve();
        }

        if (append && isFetchingMore) {
            return Promise.resolve();
        }

        const limit = Math.min(PAGE_SIZE, MAX_HITS - offset);
        if (limit <= 0) {
            hasMore = false;
            return Promise.resolve();
        }

        const activeToken = typeof token === 'number' ? token : searchToken;
        if (append) {
            isFetchingMore = true;
        }

        if (showSpinner) {
            showLoading(append ? 'Loading more...' : 'Searching...', !append);
        }

        pendingRequest = new AbortController();
        return fetch(`/search/api/?q=${encodeURIComponent(normalizedQuery)}&limit=${limit}&offset=${offset}`,
            {signal: pendingRequest.signal})
            .then(response => {
                if (!response.ok) throw new Error('Search unavailable');
                return response.json();
            })
            .then(data => {
                if (activeToken !== searchToken) {
                    return;
                }

                const responseTotal = extractTotalHits(data);
                if (responseTotal !== null) {
                    totalHits = responseTotal;
                }

                if (!Array.isArray(data?.hits)) throw new Error('Invalid search results');
                const hits = data.hits;

                if (!append) {
                    currentQuery = normalizedQuery;
                    currentOffset = 0;
                    currentHighlight = -1;
                    dropdown.scrollTop = 0;
                }

                if (!append && hits.length === 0) {
                    showNoResults();
                    hasMore = false;
                    return;
                }

                if (append && hits.length === 0) {
                    hasMore = false;
                    return;
                }

                renderHits(hits, append);
                currentOffset = offset + hits.length;

                setCount(typeof totalHits === 'number' ? totalHits : null);
                showDropdown();
                hasMore = computeHasMore();

                if (!append && restoreTargetOffset !== null) {
                    const targetOffset = restoreTargetOffset;
                    restoreTargetOffset = null;
                    loadUntilOffset(targetOffset);
                } else if (!append && restoreTargetScroll !== null) {
                    dropdown.scrollTop = restoreTargetScroll;
                    restoreTargetScroll = null;
                }
            })
            .catch(() => {
                if (activeToken !== searchToken) {
                    return;
                }
                hasMore = false;
                resultsCount.textContent = append ? 'Could not load more results.' : 'Search unavailable. Please try again.';
                resultsCount.style.display = 'block';
                showDropdown();
            })
            .finally(() => {
                if (activeToken !== searchToken) return;
                if (append) {
                    isFetchingMore = false;
                }
                if (showSpinner) {
                    hideLoading();
                }
            });
    }

    function loadUntilOffset(targetOffset) {
        if (currentOffset >= targetOffset || !hasMore) {
            if (restoreTargetScroll !== null) {
                dropdown.scrollTop = restoreTargetScroll;
                restoreTargetScroll = null;
            }
            return;
        }

        const token = searchToken;
        fetchPage(currentQuery, currentOffset, { append: true, showSpinner: false }).then(() => {
            if (token === searchToken) loadUntilOffset(targetOffset);
        });
    }

    function performSearch(query) {
        searchToken += 1;
        totalHits = null;
        currentOffset = 0;
        currentHighlight = -1;
        hasMore = false;
        return fetchPage(query, 0, { append: false, showSpinner: true, token: searchToken });
    }

    function highlightResult(index) {
        const previous = results.querySelector('.highlighted');
        previous?.classList.remove('highlighted');
        previous?.setAttribute('aria-selected', 'false');
        const item = results.children[index];
        if (!item) {
            searchInput.removeAttribute('aria-activedescendant');
            return;
        }
        item.classList.add('highlighted');
        item.setAttribute('aria-selected', 'true');
        searchInput.setAttribute('aria-activedescendant', item.id);
        // Scroll only the popup, accounting for its sticky count.
        const rect = item.getBoundingClientRect();
        const box = dropdown.getBoundingClientRect();
        const top = box.top + resultsCount.offsetHeight;
        if (rect.top < top || rect.height > box.bottom - top) dropdown.scrollTop += rect.top - top;
        else if (rect.bottom > box.bottom) dropdown.scrollTop += rect.bottom - box.bottom;
    }

    function saveSearchStateForBackNav() {
        try {
            sessionStorage.setItem('lastSearch', searchInput.value.trim());
            sessionStorage.setItem('lastSearchScroll', String(dropdown.scrollTop || 0));
            sessionStorage.setItem('lastSearchOffset', String(currentOffset || 0));
            sessionStorage.setItem('restoreOnBack', '1');
        } catch (e) {}
    }

    // Event listeners
    searchInput.addEventListener('input', function() {
        const query = this.value.trim();

        hideDropdown();
        if (query.length < 2) return;

        searchTimeout = setTimeout(() => {
            performSearch(query);
        }, 300);
    });

    // Scroll-to-load-more
    dropdown.addEventListener('scroll', function() {
        if (!dropdown.classList.contains('show')) {
            return;
        }
        if (!currentQuery || currentQuery.length < 2) {
            return;
        }
        if (isFetchingMore || !hasMore) {
            return;
        }

        const distanceToBottom = dropdown.scrollHeight - dropdown.scrollTop - dropdown.clientHeight;
        if (distanceToBottom < LOAD_MORE_THRESHOLD_PX) {
            fetchPage(currentQuery, currentOffset, { append: true, showSpinner: false });
        }
    });

    // Click results (event delegation)
    results.addEventListener('click', function(e) {
        const item = e.target.closest('.search-result-item');
        if (!item) {
            return;
        }
        saveSearchStateForBackNav();
        window.location.href = item.dataset.url;
    });

    // Keyboard navigation
    searchInput.form.addEventListener('submit', function(e) {
        searchInput.value = searchInput.value.trim();
        if (searchInput.value.length < 2) {
            e.preventDefault();
            return;
        }
        saveSearchStateForBackNav();
    });
    searchInput.addEventListener('keydown', function(e) {
        if (e.isComposing) return;
        const items = results.querySelectorAll('.search-result-item');

        switch (e.key) {
            case 'ArrowDown':
                if (!items.length) return;
                e.preventDefault();
                currentHighlight = Math.min(currentHighlight + 1, items.length - 1);
                highlightResult(currentHighlight);
                break;

            case 'ArrowUp':
                if (!items.length) return;
                e.preventDefault();
                currentHighlight = Math.max(currentHighlight - 1, -1);
                highlightResult(currentHighlight);
                break;

            case 'Enter':
                if (currentHighlight >= 0 && items[currentHighlight]) {
                    e.preventDefault();
                    saveSearchStateForBackNav();
                    window.location.href = items[currentHighlight].dataset.url;
                }
                break;

            case 'Tab':
                hideDropdown();
                break;
            case 'Escape':
                hideDropdown();
                this.blur();
                break;
        }
    });

    // Click outside to close
    document.addEventListener('click', function(e) {
        if (!document.getElementById('global-search-bar').contains(e.target)) {
            hideDropdown();
        }
    });

    // Focus search with Ctrl+K or Cmd+K
    document.addEventListener('keydown', function(e) {
        if ((e.ctrlKey || e.metaKey) && e.key === 'k') {
            e.preventDefault();
            searchInput.focus();
        }
    });

    // Restore previous search only on back/forward navigation
    try {
        const restoreFlag = sessionStorage.getItem('restoreOnBack');
        const lastSearch = sessionStorage.getItem('lastSearch');
        const lastSearchScroll = sessionStorage.getItem('lastSearchScroll');
        const lastSearchOffset = sessionStorage.getItem('lastSearchOffset');

        if (isBackNav && restoreFlag === '1' && lastSearch) {
            searchInput.value = lastSearch;

            if (lastSearchScroll !== null) {
                const y = parseInt(lastSearchScroll, 10);
                if (!Number.isNaN(y)) {
                    restoreTargetScroll = y;
                }
            }

            if (lastSearchOffset !== null) {
                const targetOffset = parseInt(lastSearchOffset, 10);
                if (!Number.isNaN(targetOffset)) {
                    restoreTargetOffset = targetOffset;
                }
            }

            performSearch(lastSearch);

            sessionStorage.removeItem('lastSearch');
            sessionStorage.removeItem('lastSearchScroll');
            sessionStorage.removeItem('lastSearchOffset');
        }
    } catch (e) {}
})();
