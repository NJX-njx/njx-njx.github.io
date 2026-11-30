import Fuse from './fuse.basic.min.js';
import { createSearch, queryTokens } from './search-core.js';

const searchBox = document.getElementById('searchbox');
const searchInput = document.getElementById('searchInput');
const searchResults = document.getElementById('searchResults');
const searchStatus = document.getElementById('searchStatus');
const noResultsText = searchBox.dataset.noResults;

async function init() {
    let search;
    let pendingSearch;
    let dismissed = false;
    const showResults = () => render(search, searchInput.value);

    searchInput.addEventListener('input', () => {
        dismissed = false;
        clearTimeout(pendingSearch);
        if (search) pendingSearch = setTimeout(showResults, 150);
    });
    searchInput.addEventListener('keydown', (event) => {
        if (event.key === 'Escape') {
            event.preventDefault();
            dismissed = true;
            clearTimeout(pendingSearch);
            searchResults.replaceChildren();
            searchStatus.textContent = '';
            searchInput.blur();
        }
    });

    try {
        const response = await fetch(searchBox.dataset.index);
        if (!response.ok) throw new Error(`Search index HTTP ${response.status}`);
        search = createSearch(await response.json(), Fuse);
    } catch (error) {
        console.error('Failed to load search index:', error);
        searchInput.disabled = true;
        searchStatus.textContent = searchBox.dataset.loadError;
        return;
    }

    if (searchInput.value && !dismissed) showResults();
}

function render(search, rawQuery) {
    const query = rawQuery.trim();
    const results = query ? search(query, 12) : [];
    searchResults.replaceChildren(...results.map(chunk => renderResult(chunk, query)));
    searchStatus.textContent = query && !results.length ? noResultsText : '';
}

function renderResult(chunk, query) {
    const item = document.createElement('li');
    const link = document.createElement('a');
    link.href = chunk.anchor ? `${chunk.permalink}#${encodeURIComponent(chunk.anchor)}` : chunk.permalink;
    link.append(textSpan('title', chunk.title));
    if (chunk.section !== chunk.title) link.append(textSpan('section', chunk.section));
    const summary = textSpan('summary');
    summary.append(...snippet(chunk, query));
    link.append(summary);
    const meta = [chunk.date, chunk.tags.slice(0, 4).join(' / ')].filter(Boolean).join(' · ');
    if (meta) link.append(textSpan('meta', meta));
    item.append(link);
    return item;
}

function textSpan(className, text = '') {
    const span = document.createElement('span');
    span.className = className;
    span.textContent = text;
    return span;
}

function snippet(chunk, query) {
    const match = ['content', 'summary', 'section'].map((key) => chunk._matches.find((m) => m.key === key && m.indices.length)).find(Boolean);
    if (match) {
        const longest = match.indices.reduce((best, range) => (range[1] - range[0] > best[1] - best[0] ? range : best));
        return highlight(String(chunk[match.key]), longest[0], longest[1]);
    }

    const text = chunk.content || chunk.summary;
    const lower = text.toLowerCase();
    for (const needle of [query.toLowerCase(), ...queryTokens(query)]) {
        const at = lower.indexOf(needle);
        if (at >= 0) return highlight(text, at, at + needle.length - 1);
    }
    const compact = text.replace(/\s+/g, ' ').trim();
    return [compact.length > 180 ? `${compact.slice(0, 180)}...` : compact];
}

function highlight(text, start, end) {
    const from = Math.max(0, start - 70);
    const to = Math.min(text.length, end + 90);
    const mark = document.createElement('mark');
    mark.textContent = text.slice(start, end + 1);
    return [
        (from > 0 ? '...' : '') + text.slice(from, start),
        mark,
        text.slice(end + 1, to) + (to < text.length ? '...' : '')
    ];
}

init();
