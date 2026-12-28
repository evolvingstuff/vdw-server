/* The VitaminDWiki AI chat. Runs on the chat subdomain, usually in a frame on a wiki page.

   The reader's API key and conversation stay in this browser: the key goes straight to the
   AI provider they chose, and the only requests to VitaminDWiki are config.json (the
   assistant's instructions and tools) and /tool (searching and reading wiki pages).

   No inline scripts or HTML strings: the page's Content-Security-Policy forbids them, and
   model answers are untrusted text, so everything is built as DOM nodes. */
(function () {
    'use strict';

    const MAX_TOOL_ROUNDS = 10;      // model -> tools -> model ... per question
    const HISTORY_SENT = 21;         // earlier messages sent with a question (ends on the new one)
    const HISTORY_KEPT = 60;         // messages kept in this browser
    const MAX_ANSWER_TOKENS = 8000;

    const PROVIDERS = {
        anthropic: {name: 'Claude', keyUrl: 'https://platform.claude.com/settings/keys', keyLink: 'Get a Claude API key from Anthropic'},
        openai: {name: 'OpenAI', keyUrl: 'https://platform.openai.com/api-keys', keyLink: 'Get an API key from OpenAI'},
        gemini: {name: 'Gemini', keyUrl: 'https://aistudio.google.com/apikey', keyLink: 'Get a Gemini API key from Google'},
    };

    // --- storage (falls back to memory when the browser blocks it) --------------------

    function makeStore(getStorage) {
        const memory = {};
        return {
            get(name) {
                try { const value = getStorage().getItem(name); if (value !== null) return value; } catch (error) { /* blocked */ }
                return Object.prototype.hasOwnProperty.call(memory, name) ? memory[name] : null;
            },
            set(name, value) {
                memory[name] = value;
                try { getStorage().setItem(name, value); } catch (error) { /* blocked or full */ }
            },
            remove(name) {
                delete memory[name];
                try { getStorage().removeItem(name); } catch (error) { /* blocked */ }
            },
        };
    }
    const kept = makeStore(() => window.localStorage);       // survives closing the browser
    const session = makeStore(() => window.sessionStorage);  // gone when the tab closes

    function readJson(store, name, fallback) {
        try { const value = JSON.parse(store.get(name)); return value === null ? fallback : value; } catch (error) { return fallback; }
    }

    const keyName = (provider) => `vdw-chat-key-${provider}`;
    const getKey = (provider) => kept.get(keyName(provider)) || session.get(keyName(provider)) || '';
    function saveKey(provider, key, remember) {
        kept.remove(keyName(provider));
        session.remove(keyName(provider));
        (remember ? kept : session).set(keyName(provider), key);
    }
    function forgetKey(provider) {
        kept.remove(keyName(provider));
        session.remove(keyName(provider));
    }

    // --- state --------------------------------------------------------------------------

    let config = null;                // from config.json
    let prefs = readJson(kept, 'vdw-chat-prefs', {});  // {provider, models: {provider: modelId}, remember}
    if (typeof prefs !== 'object' || Array.isArray(prefs)) prefs = {};
    prefs.models = prefs.models || {};
    let history = loadHistory();      // [{role: 'user'|'assistant', text}]
    let page = null;                  // the wiki page the chat is shown on: {title, url, slug}
    let parentOrigin = '';
    let running = null;               // AbortController while a question is being answered
    const modelLists = {};            // `${provider}:${key}` -> [{id, name}]
    const embedded = window.parent !== window;

    function loadHistory() {
        const saved = readJson(kept, 'vdw-chat-history', []);
        if (!Array.isArray(saved) || saved.length % 2) return [];
        const valid = saved.every((message, index) =>
            message && typeof message.text === 'string' && message.role === (index % 2 ? 'assistant' : 'user'));
        return valid ? saved : [];
    }

    function saveHistory() {
        if (history.length > HISTORY_KEPT) history = history.slice(-HISTORY_KEPT);
        kept.set('vdw-chat-history', JSON.stringify(history));
    }

    const savePrefs = () => kept.set('vdw-chat-prefs', JSON.stringify(prefs));

    // --- small DOM helpers --------------------------------------------------------------

    const $ = (id) => document.getElementById(id);

    function el(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    // --- Markdown -> DOM ------------------------------------------------------------------

    const INLINE_RE = new RegExp([
        '(`[^`\\n]+`)',                                         // 1 code
        '\\*\\*([^\\n]+?)\\*\\*',                               // 2 bold
        '__([^\\n]+?)__',                                       // 3 bold
        '\\*([^\\s*][^*\\n]*?)\\*',                             // 4 italic
        '\\b_([^_\\n]+?)_\\b',                                  // 5 italic
        '\\[([^\\]\\n]+)\\]\\(([^)\\s]+)(?:\\s+"[^"]*")?\\)',   // 6 link text, 7 link address
        '(https?:\\/\\/[^\\s<>()\\[\\]]+)',                     // 8 bare address
    ].join('|'), 'g');

    function linkNode(address, label) {
        let url;
        try { url = new URL(address); } catch (error) { return null; }
        if (url.protocol !== 'http:' && url.protocol !== 'https:') return null;
        const link = el('a');
        const onWiki = config && url.origin === config.wiki_origin;
        if (onWiki && parentOrigin) {
            // Open wiki pages in the window the chat sits in (on a local copy of the site, that copy).
            const parent = new URL(parentOrigin);
            url.protocol = parent.protocol;
            url.host = parent.host;
            link.target = '_top';
        } else {
            link.target = '_blank';
            link.rel = 'noopener noreferrer';
        }
        link.href = url.href;
        if (label === undefined) link.textContent = address; else renderInline(label, link);
        return link;
    }

    function renderInline(text, parent) {
        let last = 0;
        INLINE_RE.lastIndex = 0;
        const matches = Array.from(text.matchAll(INLINE_RE));
        for (const match of matches) {
            if (match.index > last) parent.append(text.slice(last, match.index));
            last = match.index + match[0].length;
            if (match[1]) {
                parent.append(el('code', '', match[1].slice(1, -1)));
            } else if (match[2] !== undefined || match[3] !== undefined) {
                renderInline(match[2] !== undefined ? match[2] : match[3], parent.appendChild(el('strong')));
            } else if (match[4] !== undefined || match[5] !== undefined) {
                renderInline(match[4] !== undefined ? match[4] : match[5], parent.appendChild(el('em')));
            } else if (match[6] !== undefined) {
                const link = linkNode(match[7], match[6]);
                if (link) parent.append(link); else parent.append(match[0]);
            } else {
                const trailing = /[.,;:!?'"]+$/.exec(match[8]);
                const address = trailing ? match[8].slice(0, -trailing[0].length) : match[8];
                const link = linkNode(address);
                if (link) parent.append(link); else parent.append(address);
                if (trailing) parent.append(trailing[0]);
            }
        }
        if (last < text.length) parent.append(text.slice(last));
    }

    const LIST_ITEM_RE = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
    const HEADING_RE = /^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$/;
    const RULE_RE = /^\s*([-*_])(\s*\1){2,}\s*$/;
    const FENCE_RE = /^\s*```/;
    const QUOTE_RE = /^\s*>\s?/;
    const TABLE_DIVIDER_RE = /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/;

    const isBlank = (line) => /^\s*$/.test(line);
    const indentOf = (line) => /^\s*/.exec(line)[0].length;
    const tableStartsAt = (lines, i) =>
        lines[i].includes('|') && i + 1 < lines.length && lines[i + 1].includes('|') && TABLE_DIVIDER_RE.test(lines[i + 1]);
    const startsBlock = (lines, i) =>
        FENCE_RE.test(lines[i]) || HEADING_RE.test(lines[i]) || RULE_RE.test(lines[i]) || QUOTE_RE.test(lines[i]) ||
        LIST_ITEM_RE.test(lines[i]) || tableStartsAt(lines, i);

    function tableCells(line) {
        return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((cell) => cell.trim());
    }

    function renderList(lines, start, parent) {
        const base = indentOf(lines[start]);
        const numbered = (line) => /^\s*\d/.test(line);
        const ordered = numbered(lines[start]);
        const list = parent.appendChild(el(ordered ? 'ol' : 'ul'));
        let i = start;
        while (i < lines.length) {
            const item = LIST_ITEM_RE.exec(lines[i]);
            if (!item || item[1].length > base + 1 || item[1].length < base || numbered(lines[i]) !== ordered) break;
            const node = list.appendChild(el('li'));
            renderInline(item[3], node);
            i += 1;
            const nested = [];   // deeper-indented lines belong to this item
            while (i < lines.length) {
                if (!isBlank(lines[i]) && indentOf(lines[i]) > base + 1) { nested.push(lines[i]); i += 1; continue; }
                if (isBlank(lines[i]) && i + 1 < lines.length && !isBlank(lines[i + 1]) && indentOf(lines[i + 1]) > base + 1) {
                    nested.push(''); i += 1; continue;
                }
                break;
            }
            if (nested.length) {
                const cut = Math.min(...nested.filter((line) => !isBlank(line)).map(indentOf));
                renderBlocks(nested.map((line) => line.slice(cut)), node);
            }
            // A blank line between two items of the same list doesn't end it.
            if (i + 1 < lines.length && isBlank(lines[i]) && LIST_ITEM_RE.test(lines[i + 1]) && indentOf(lines[i + 1]) === base &&
                numbered(lines[i + 1]) === ordered) i += 1;
        }
        return i;
    }

    function renderBlocks(lines, parent) {
        let i = 0;
        while (i < lines.length) {
            const line = lines[i];
            let match;
            if (isBlank(line)) {
                i += 1;
            } else if (FENCE_RE.test(line)) {
                const code = [];
                i += 1;
                while (i < lines.length && !FENCE_RE.test(lines[i])) { code.push(lines[i]); i += 1; }
                i += 1;
                parent.appendChild(el('pre')).appendChild(el('code', '', code.join('\n')));
            } else if ((match = HEADING_RE.exec(line))) {
                // The panel is narrow and has its own title, so answer headings start at h3.
                renderInline(match[2], parent.appendChild(el(`h${Math.min(match[1].length + 2, 5)}`)));
                i += 1;
            } else if (RULE_RE.test(line)) {
                parent.appendChild(el('hr'));
                i += 1;
            } else if (QUOTE_RE.test(line)) {
                const quoted = [];
                while (i < lines.length && QUOTE_RE.test(lines[i])) { quoted.push(lines[i].replace(QUOTE_RE, '')); i += 1; }
                renderBlocks(quoted, parent.appendChild(el('blockquote')));
            } else if (tableStartsAt(lines, i)) {
                const table = parent.appendChild(el('div', 'table-wrap')).appendChild(el('table'));
                const head = table.appendChild(el('thead')).appendChild(el('tr'));
                tableCells(line).forEach((cell) => renderInline(cell, head.appendChild(el('th'))));
                const body = table.appendChild(el('tbody'));
                i += 2;
                while (i < lines.length && !isBlank(lines[i]) && lines[i].includes('|')) {
                    const row = body.appendChild(el('tr'));
                    tableCells(lines[i]).forEach((cell) => renderInline(cell, row.appendChild(el('td'))));
                    i += 1;
                }
            } else if (LIST_ITEM_RE.test(line)) {
                i = renderList(lines, i, parent);
            } else {
                const text = [line.trim()];
                i += 1;
                while (i < lines.length && !isBlank(lines[i]) && !startsBlock(lines, i)) { text.push(lines[i].trim()); i += 1; }
                renderInline(text.join(' '), parent.appendChild(el('p')));
            }
        }
    }

    function renderMarkdown(text, parent) {
        renderBlocks(text.replace(/\r\n?/g, '\n').split('\n'), parent);
    }

    // --- talking to the AI providers --------------------------------------------------

    function statusError(status, data, who) {
        if (Array.isArray(data)) data = data[0];
        let detail = data && data.error;
        if (detail && typeof detail === 'object') detail = detail.message;
        detail = typeof detail === 'string' && detail ? ` ${who} said: “${detail}”` : '';
        if (status === 401 || status === 403) {
            return new Error(`${who} did not accept the API key. Check the key in Settings.${detail}`);
        }
        if (status === 429) {
            return new Error(`${who} is limiting your requests, or your account is out of credit.${detail}`);
        }
        if (!status) return new Error(`${who} reported a problem while answering.${detail}`);
        return new Error(`${who} returned an error (${status}).${detail}`);
    }

    async function request(url, options, who) {
        let response;
        try {
            response = await fetch(url, options);
        } catch (error) {
            if (error.name === 'AbortError') throw error;
            throw new Error(`Could not reach ${who}. Check your internet connection and try again.`);
        }
        if (response.ok) return response;
        let data = null;
        try { data = await response.json(); } catch (error) { /* not JSON */ }
        throw statusError(response.status, data, who);
    }

    async function requestJson(url, options, who) {
        const response = await request(url, options, who);
        try { return await response.json(); } catch (error) { throw new Error(`${who} sent an answer that could not be read.`); }
    }

    /* POST and read the reply as a stream of server-sent events, giving each event's JSON. */
    async function* streamJson(url, headers, body, signal, who) {
        const response = await request(url, {
            method: 'POST',
            headers: Object.assign({'content-type': 'application/json'}, headers),
            body: JSON.stringify(body),
            signal,
        }, who);
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = '';
        const events = function* (final) {
            for (;;) {
                const end = /\r?\n\r?\n/.exec(buffer);
                if (!end && !(final && buffer.trim())) return;
                const raw = end ? buffer.slice(0, end.index) : buffer;
                buffer = end ? buffer.slice(end.index + end[0].length) : '';
                const data = raw.split(/\r?\n/).filter((line) => line.startsWith('data:')).map((line) => line.slice(5).trim()).join('\n');
                if (!data || data === '[DONE]') continue;
                let event;
                try { event = JSON.parse(data); } catch (error) { continue; }
                yield event;
            }
        };
        for (;;) {
            let chunk;
            try {
                chunk = await reader.read();
            } catch (error) {
                if (error.name === 'AbortError') throw error;
                throw new Error(`The connection to ${who} was lost while it was answering. Try again.`);
            }
            if (chunk.done) break;
            buffer += decoder.decode(chunk.value, {stream: true});
            yield* events(false);
        }
        yield* events(true);
    }

    function parseArguments(text) {
        try { const value = JSON.parse(text || '{}'); return value && typeof value === 'object' ? value : {}; } catch (error) { return {}; }
    }

    /* Each adapter:
         models(key, signal)      -> [{id, name}], best first
         start(turns, context)    -> the provider's own message list
         send(context, messages, onText)  -> {text, calls: [{id, name, args}], note}; adds the reply to
                                  messages, and calls onText(text so far) as the answer streams in
         addResults(messages, results)   results: [{id, name, text, isError}]
       context: {key, model, system, tools, signal, final}; final means "answer now, no more tools". */
    const ADAPTERS = {
        anthropic: {
            headers(key) {
                return {
                    'x-api-key': key,
                    'anthropic-version': '2023-06-01',
                    'anthropic-dangerous-direct-browser-access': 'true',  // this is the reader's own key, in their browser
                };
            },
            async models(key, signal) {
                const data = await requestJson('https://api.anthropic.com/v1/models?limit=100', {headers: this.headers(key), signal}, 'Anthropic');
                const models = (data.data || []).map((model) => ({id: model.id, name: model.display_name || model.id}));
                const preferred = models.findIndex((model) => model.id === 'claude-opus-5-5');
                if (preferred > 0) models.unshift(models.splice(preferred, 1)[0]);
                return models;
            },
            start(turns) {
                return turns.map((turn) => ({role: turn.role, content: turn.text}));
            },
            async send(context, messages, onText) {
                const body = {
                    model: context.model,
                    max_tokens: MAX_ANSWER_TOKENS,
                    stream: true,
                    system: [{type: 'text', text: context.system, cache_control: {type: 'ephemeral'}}],
                    tools: context.tools.map((tool) => ({name: tool.name, description: tool.description, input_schema: tool.parameters})),
                    messages,
                };
                if (context.final) body.tool_choice = {type: 'none'};
                const blocks = [];
                const partialInput = {};   // tool arguments arrive as pieces of JSON text
                let stopReason = '';
                const textSoFar = () => blocks.filter((block) => block && block.type === 'text').map((block) => block.text).join('');
                for await (const event of streamJson('https://api.anthropic.com/v1/messages', this.headers(context.key), body, context.signal, 'Anthropic')) {
                    if (event.type === 'content_block_start') {
                        blocks[event.index] = Object.assign({}, event.content_block);
                        if (event.content_block.type === 'tool_use') partialInput[event.index] = '';
                    } else if (event.type === 'content_block_delta' && blocks[event.index]) {
                        const block = blocks[event.index];
                        const delta = event.delta || {};
                        if (delta.type === 'text_delta') { block.text = (block.text || '') + delta.text; onText(textSoFar()); }
                        else if (delta.type === 'input_json_delta') partialInput[event.index] += delta.partial_json;
                        else if (delta.type === 'thinking_delta') block.thinking = (block.thinking || '') + delta.thinking;
                        else if (delta.type === 'signature_delta') block.signature = delta.signature;
                    } else if (event.type === 'content_block_stop' && event.index in partialInput) {
                        blocks[event.index].input = parseArguments(partialInput[event.index]);
                    } else if (event.type === 'message_delta' && event.delta && event.delta.stop_reason) {
                        stopReason = event.delta.stop_reason;
                    } else if (event.type === 'error') {
                        throw statusError(0, event, 'Anthropic');
                    }
                }
                const content = blocks.filter(Boolean);
                messages.push({role: 'assistant', content});
                return {
                    text: textSoFar(),
                    calls: content.filter((block) => block.type === 'tool_use').map((block) => ({id: block.id, name: block.name, args: block.input})),
                    note: stopReason === 'max_tokens' ? 'cut' : stopReason === 'refusal' ? 'declined' : '',
                };
            },
            addResults(messages, results) {
                messages.push({
                    role: 'user',
                    content: results.map((result) => ({type: 'tool_result', tool_use_id: result.id, content: result.text, is_error: result.isError})),
                });
            },
        },

        openai: {
            headers(key) {
                return {authorization: `Bearer ${key}`};
            },
            async models(key, signal) {
                const data = await requestJson('https://api.openai.com/v1/models', {headers: this.headers(key), signal}, 'OpenAI');
                const chat = (data.data || []).map((model) => model.id).filter((id) =>
                    /^(gpt-|o\d|chatgpt-)/.test(id) &&
                    !/(audio|realtime|tts|transcribe|image|embedding|search|instruct|moderation|codex)/.test(id));
                // Plain names such as "gpt-5.2" first, highest version first; dated and variant names after.
                const version = (id) => { const match = /^gpt-(\d+(?:\.\d+)?)$/.exec(id); return match ? parseFloat(match[1]) : -1; };
                chat.sort((a, b) => version(b) - version(a) || (a < b ? 1 : -1));
                return chat.map((id) => ({id, name: id}));
            },
            start(turns, context) {
                return [{role: 'system', content: context.system}].concat(turns.map((turn) => ({role: turn.role, content: turn.text})));
            },
            async send(context, messages, onText) {
                const body = {
                    model: context.model,
                    stream: true,
                    messages,
                    tools: context.tools.map((tool) => ({type: 'function', function: {name: tool.name, description: tool.description, parameters: tool.parameters}})),
                };
                if (context.final) body.tool_choice = 'none';
                let text = '';
                let refusal = '';
                let finishReason = '';
                const calls = [];   // pieces of each tool call arrive by index
                for await (const event of streamJson('https://api.openai.com/v1/chat/completions', this.headers(context.key), body, context.signal, 'OpenAI')) {
                    if (event.error) throw statusError(0, event, 'OpenAI');
                    const choice = (event.choices || [])[0];
                    if (!choice) continue;
                    if (choice.finish_reason) finishReason = choice.finish_reason;
                    const delta = choice.delta || {};
                    if (delta.content) { text += delta.content; onText(text); }
                    if (delta.refusal) refusal += delta.refusal;
                    (delta.tool_calls || []).forEach((piece) => {
                        const call = calls[piece.index] || (calls[piece.index] = {id: '', type: 'function', function: {name: '', arguments: ''}});
                        if (piece.id) call.id = piece.id;
                        if (piece.function && piece.function.name) call.function.name += piece.function.name;
                        if (piece.function && piece.function.arguments) call.function.arguments += piece.function.arguments;
                    });
                }
                const toolCalls = calls.filter(Boolean);
                const reply = {role: 'assistant', content: text};
                if (toolCalls.length) reply.tool_calls = toolCalls;
                messages.push(reply);
                return {
                    text: text || refusal,
                    calls: toolCalls.map((call) => ({id: call.id, name: call.function.name, args: parseArguments(call.function.arguments)})),
                    note: finishReason === 'length' ? 'cut' : finishReason === 'content_filter' ? 'declined' : '',
                };
            },
            addResults(messages, results) {
                results.forEach((result) => messages.push({role: 'tool', tool_call_id: result.id, content: result.text}));
            },
        },

        gemini: {
            headers(key) {
                return {'x-goog-api-key': key};
            },
            async models(key, signal) {
                const data = await requestJson('https://generativelanguage.googleapis.com/v1beta/models?pageSize=1000', {headers: this.headers(key), signal}, 'Google');
                const models = (data.models || [])
                    .filter((model) => (model.supportedGenerationMethods || []).includes('generateContent'))
                    .map((model) => ({id: model.name.replace(/^models\//, ''), name: model.displayName || model.name}))
                    .filter((model) => /^gemini-/.test(model.id) && !/(embedding|image|tts|audio|live|robotics|computer-use)/.test(model.id));
                // Highest version first, and "pro" before the smaller models of the same version.
                const version = (id) => { const match = /^gemini-(\d+(?:\.\d+)?)/.exec(id); return match ? parseFloat(match[1]) : 0; };
                const rank = (id) => (/-pro/.test(id) ? 0 : 1);
                models.sort((a, b) => version(b.id) - version(a.id) || rank(a.id) - rank(b.id) || a.id.length - b.id.length);
                return models;
            },
            // Gemini accepts a subset of JSON Schema for tool parameters.
            schema(value) {
                if (Array.isArray(value)) return value.map((item) => this.schema(item));
                if (!value || typeof value !== 'object') return value;
                const copy = {};
                Object.keys(value).forEach((name) => {
                    if (name === 'additionalProperties' || name === 'default') return;
                    copy[name] = name === 'properties'
                        ? Object.fromEntries(Object.entries(value[name]).map(([property, schema]) => [property, this.schema(schema)]))
                        : this.schema(value[name]);
                });
                return copy;
            },
            start(turns) {
                return turns.map((turn) => ({role: turn.role === 'assistant' ? 'model' : 'user', parts: [{text: turn.text}]}));
            },
            async send(context, messages, onText) {
                const body = {
                    systemInstruction: {parts: [{text: context.system}]},
                    contents: messages,
                    tools: [{functionDeclarations: context.tools.map((tool) => ({name: tool.name, description: tool.description, parameters: this.schema(tool.parameters)}))}],
                };
                if (context.final) body.toolConfig = {functionCallingConfig: {mode: 'NONE'}};
                const url = `https://generativelanguage.googleapis.com/v1beta/models/${encodeURIComponent(context.model)}:streamGenerateContent?alt=sse`;
                const parts = [];
                let finishReason = '';
                let blockReason = '';
                const textSoFar = () => parts.filter((part) => typeof part.text === 'string' && !part.thought).map((part) => part.text).join('');
                for await (const event of streamJson(url, this.headers(context.key), body, context.signal, 'Google')) {
                    if (event.error) throw statusError(0, event, 'Google');
                    if (event.promptFeedback && event.promptFeedback.blockReason) blockReason = event.promptFeedback.blockReason;
                    const candidate = (event.candidates || [])[0];
                    if (!candidate) continue;
                    if (candidate.finishReason) finishReason = candidate.finishReason;
                    const fresh = (candidate.content && candidate.content.parts) || [];
                    if (fresh.length) { parts.push(...fresh); onText(textSoFar()); }
                }
                if (!parts.length) {
                    const reason = blockReason || (finishReason !== 'STOP' && finishReason);
                    throw new Error(`Gemini returned no answer${reason ? ` (${reason})` : ''}.`);
                }
                // The reply goes back unchanged: newer Gemini models need the signatures on its parts.
                messages.push({role: 'model', parts});
                return {
                    text: textSoFar(),
                    calls: parts.filter((part) => part.functionCall).map((part) => ({
                        id: part.functionCall.id || '', name: part.functionCall.name, args: part.functionCall.args || {},
                    })),
                    note: finishReason === 'MAX_TOKENS' ? 'cut' : finishReason === 'SAFETY' ? 'declined' : '',
                };
            },
            addResults(messages, results) {
                messages.push({
                    role: 'user',
                    parts: results.map((result) => {
                        const response = {name: result.name, response: result.isError ? {error: result.text} : {result: result.text}};
                        if (result.id) response.id = result.id;
                        return {functionResponse: response};
                    }),
                });
            },
        },
    };

    // --- wiki tools ---------------------------------------------------------------------

    async function runTool(call, signal) {
        try {
            const response = await fetch('tool', {
                method: 'POST',
                headers: {'content-type': 'application/json'},
                body: JSON.stringify({name: call.name, arguments: call.args}),
                signal,
            });
            if (response.status === 429) return {text: 'VitaminDWiki is receiving too many requests. Wait a moment before trying again.', isError: true};
            const data = await response.json();
            return {text: String(data.text), isError: Boolean(data.is_error)};
        } catch (error) {
            if (error.name === 'AbortError') throw error;
            return {text: 'VitaminDWiki could not be reached.', isError: true};
        }
    }

    /* Tell VitaminDWiki that something happened, for its usage counts: only the kind of event
       and the provider's name, never the question or the key. */
    function report(event, provider) {
        fetch('event', {
            method: 'POST',
            headers: {'content-type': 'application/json'},
            body: JSON.stringify({event, provider}),
            keepalive: true,
        }).catch(() => { /* counting must never get in the way */ });
    }

    function describeCall(call) {
        const args = call.args || {};
        const quote = (value) => `“${String(value).slice(0, 80)}”`;
        switch (call.name) {
            case 'search': return `Searching for ${quote(args.query || '')}`;
            case 'fetch': return `Reading ${quote(args.id || '')}`;
            case 'preview_pages': return 'Reading article excerpts';
            case 'list_pdfs': return 'Finding attached PDFs';
            case 'read_pdf': return `Reading PDF from page ${Number(args.page) || 1}`;
            case 'continue_page': return `Reading more of ${quote(args.id || '')}`;
            case 'find_topics': return args.query ? `Looking up topics like ${quote(args.query)}` : 'Listing topics';
            case 'topic_pages': return `Listing pages on ${quote((Array.isArray(args.topics) ? args.topics : []).join(' + '))}`;
            case 'recent_pages': return 'Checking the newest pages';
            default: return `Using ${call.name}`;
        }
    }

    function systemText() {
        let text = config.instructions;
        if (page && page.title) {
            const title = String(page.title).slice(0, 200);
            text += `\n\nThe reader has this VitaminDWiki page open: "${title}"`;
            if (page.slug) text += ` (id: ${String(page.slug).slice(0, 200)})`;
            text += '. If they say "this page", they mean it';
            text += page.slug ? '; read it with fetch before answering about it.' : '.';
        }
        return text;
    }

    /* Answer the last message in `turns`, letting the model use the wiki tools. */
    async function answer(turns, signal, onStep, onText) {
        const provider = prefs.provider;
        const adapter = ADAPTERS[provider];
        const context = {
            key: getKey(provider), model: prefs.models[provider], system: systemText(), tools: config.tools, signal, final: false,
        };
        const messages = adapter.start(turns, context);
        for (let round = 0; ; round += 1) {
            context.final = round >= MAX_TOOL_ROUNDS;
            onStep(round === 0 ? 'Thinking' : 'Reading what it found');
            const reply = await adapter.send(context, messages, onText);
            if (!reply.calls.length || reply.note || context.final) {
                let text = reply.text.trim();
                if (reply.note === 'cut') text += '\n\n*(The answer was cut off because it got too long.)*';
                if (reply.note === 'declined' && !text) text = 'The AI model declined to answer this.';
                return text || 'The AI model gave no answer. Try asking in a different way.';
            }
            onText('');   // what it said before using a tool ("Let me search…") is not the answer
            const results = [];
            for (const call of reply.calls) {
                onStep(describeCall(call));
                const result = await runTool(call, signal);
                results.push({id: call.id, name: call.name, text: result.text, isError: result.isError});
            }
            adapter.addResults(messages, results);
        }
    }

    // --- onscreen keyboards -------------------------------------------------------------

    const touchScreen = navigator.maxTouchPoints > 0 || window.matchMedia('(any-pointer: coarse)').matches;
    function focusOnDesktop(field) {
        if (!touchScreen) field.focus();
    }

    // Embedded chats resize with the frame. When opened directly, fit the app itself.
    function fitChat() {
        const viewport = window.visualViewport;
        if (!embedded && viewport && viewport.height) {
            document.body.style.position = 'fixed';
            document.body.style.insetInline = '0';
            document.body.style.top = viewport.offsetTop + 'px';
            document.body.style.height = viewport.height + 'px';
        }
        if (document.activeElement !== $('key')) return;
        // Scroll only the settings form, never the article behind the frame.
        const form = $('setup');
        const area = form.getBoundingClientRect();
        const field = $('key').getBoundingClientRect();
        if (field.top < area.top + 28 || field.bottom > area.bottom - 12) {
            form.scrollTop += field.top - area.top - (area.height - field.height) / 2;
        }
    }
    window.addEventListener('resize', fitChat);
    if (!embedded && window.visualViewport) {
        window.visualViewport.addEventListener('resize', fitChat);
        window.visualViewport.addEventListener('scroll', fitChat);
        fitChat();
    }

    if (touchScreen) {
        const hide = $('hide-keyboard');
        const fields = [$('input'), $('key')];
        for (const field of fields) {
            field.addEventListener('focus', () => {
                hide.hidden = false;
                requestAnimationFrame(fitChat);
            });
            field.addEventListener('blur', () => { hide.hidden = true; });
        }
        function dismissKeyboard() {
            if (fields.includes(document.activeElement)) document.activeElement.blur();
        }
        // Keep the control in place until its click arrives.
        hide.addEventListener('mousedown', (event) => event.preventDefault());
        hide.addEventListener('click', dismissKeyboard);

        // A deliberate downward swipe dismisses without cancelling native scrolling or zoom.
        let start;
        document.addEventListener('touchstart', (event) => {
            start = !hide.hidden && event.touches.length === 1 ? event.touches[0] : null;
        }, {passive: true});
        document.addEventListener('touchcancel', () => { start = null; });
        document.addEventListener('touchend', (event) => {
            if (!start) return;
            const end = event.changedTouches[0];
            const dy = end.clientY - start.clientY;
            if (dy >= 50 && dy > Math.abs(end.clientX - start.clientX) * 1.5) dismissKeyboard();
            start = null;
        }, {passive: true});
    }

    // --- chat view ----------------------------------------------------------------------

    function scrollToEnd() {
        const messages = $('messages');
        messages.scrollTop = messages.scrollHeight;
    }

    function addMessage(role, text) {
        const node = el('div', `message ${role}`);
        if (role === 'assistant') renderMarkdown(text, node); else node.textContent = text;
        $('messages').appendChild(node);
        return node;
    }

    function showWelcome() {
        const welcome = el('div', 'welcome');
        welcome.appendChild(el('p', '', 'Ask a question and the AI will search VitaminDWiki and answer with links to the pages it used.'));
        const suggestions = welcome.appendChild(el('div', 'suggestions'));
        const questions = ['What does VitaminDWiki say about vitamin D and COVID?', 'What are the newest pages on VitaminDWiki?'];
        if (page && page.slug) questions.unshift('Summarize this page');
        questions.forEach((question) => {
            const button = suggestions.appendChild(el('button', '', question));
            button.type = 'button';
            button.addEventListener('click', () => ask(question));
        });
        $('messages').appendChild(welcome);
    }

    function renderConversation() {
        $('messages').replaceChildren();
        if (!history.length) showWelcome();
        history.forEach((message) => addMessage(message.role, message.text));
        scrollToEnd();
    }

    function setRunning(controller) {
        running = controller;
        $('send').textContent = controller ? 'Stop' : 'Send';
        $('new-chat').disabled = Boolean(controller);
        $('open-settings').disabled = Boolean(controller);
    }

    async function ask(text) {
        text = text.trim();
        if (!text || running) return;
        if (touchScreen) $('input').blur();
        const welcome = $('messages').querySelector('.welcome');
        if (welcome) welcome.remove();
        $('messages').querySelectorAll('.problem').forEach((node) => node.remove());

        history.push({role: 'user', text});
        report('question', prefs.provider);
        const question = addMessage('user', text);
        $('input').value = '';

        const working = el('div', 'working');
        const steps = working.appendChild(el('ul'));
        $('messages').appendChild(working);
        const live = $('messages').appendChild(el('div', 'message assistant'));   // the answer as it arrives
        const messages = $('messages');
        const followed = () => messages.scrollHeight - messages.scrollTop - messages.clientHeight < 80;
        const onStep = (label) => {
            const follow = followed();
            steps.querySelectorAll('.current').forEach((node) => node.classList.remove('current'));
            steps.appendChild(el('li', 'current', label));
            if (follow) scrollToEnd();
        };
        let pending = null;   // newest text waiting for the next screen refresh
        const onText = (soFar) => {
            const idle = pending === null;
            pending = soFar;
            if (!idle) return;
            window.requestAnimationFrame(() => {
                if (pending === null) return;
                const follow = followed();
                live.replaceChildren();
                renderMarkdown(pending, live);
                pending = null;
                if (follow) scrollToEnd();   // keeps up with the answer unless the reader scrolled up
            });
        };

        const controller = new AbortController();
        setRunning(controller);
        try {
            const reply = await answer(history.slice(-HISTORY_SENT), controller.signal, onStep, onText);
            history.push({role: 'assistant', text: reply});
            saveHistory();
            const follow = followed();
            pending = null;
            working.remove();
            live.replaceChildren();
            renderMarkdown(reply, live);
            if (follow) scrollToEnd();
        } catch (error) {
            // The question goes back into the box so it can be sent again.
            history.pop();
            pending = null;
            working.remove();
            live.remove();
            question.remove();
            $('input').value = text;
            if (error.name !== 'AbortError') {
                addMessage('problem', error.message || 'Something went wrong. Please try again.');
                scrollToEnd();
            }
            if (!history.length && !$('messages').children.length) showWelcome();
        } finally {
            setRunning(null);
            focusOnDesktop($('input'));
        }
    }

    // --- setup view ---------------------------------------------------------------------

    const selectedProvider = () => {
        const checked = document.querySelector('input[name="provider"]:checked');
        return checked ? checked.value : 'anthropic';
    };

    function showSetupError(message) {
        $('setup-error').textContent = message || '';
        $('setup-error').hidden = !message;
    }

    function fillModels(provider, models) {
        const select = $('model');
        select.replaceChildren();
        models.forEach((model) => {
            const option = el('option', '', model.name === model.id ? model.id : `${model.name} (${model.id})`);
            option.value = model.id;
            select.appendChild(option);
        });
        const saved = prefs.models[provider];
        if (saved && models.some((model) => model.id === saved)) select.value = saved;
        $('model-row').hidden = !models.length;
    }

    async function loadModels(provider, key) {
        const cacheKey = `${provider}:${key}`;
        if (!modelLists[cacheKey]) {
            const models = await ADAPTERS[provider].models(key);
            if (!models.length) throw new Error(`${PROVIDERS[provider].name} listed no chat models for this key.`);
            modelLists[cacheKey] = models;
        }
        return modelLists[cacheKey];
    }

    /* Show the saved key and model list of the selected provider. */
    function showProvider() {
        const provider = selectedProvider();
        const key = getKey(provider);
        $('key').value = key;
        $('key-link').href = PROVIDERS[provider].keyUrl;
        $('key-link').textContent = PROVIDERS[provider].keyLink;
        $('forget').hidden = !key;
        $('model-row').hidden = true;
        showSetupError('');
        if (key) {
            loadModels(provider, key).then((models) => {
                if (selectedProvider() === provider && $('key').value === key) fillModels(provider, models);
            }).catch(() => { /* shown when they press Save */ });
        }
    }

    function showSetup() {
        const provider = prefs.provider && PROVIDERS[prefs.provider] ? prefs.provider : 'anthropic';
        document.querySelector(`input[name="provider"][value="${provider}"]`).checked = true;
        $('remember').checked = prefs.remember !== false;
        $('cancel-setup').hidden = !ready();
        showProvider();
        show('setup');
        focusOnDesktop($('key'));
    }

    async function saveSetup(event) {
        event.preventDefault();
        const provider = selectedProvider();
        const key = $('key').value.trim();
        if (!key) { showSetupError('Paste your API key first.'); return; }
        if (touchScreen) $('key').blur();
        $('save').disabled = true;
        $('save').textContent = 'Checking the key…';
        showSetupError('');
        try {
            const models = await loadModels(provider, key);
            const listed = !$('model-row').hidden && models.some((model) => model.id === $('model').value);
            prefs.models[provider] = listed ? $('model').value : models[0].id;
            prefs.provider = provider;
            prefs.remember = $('remember').checked;
            savePrefs();
            saveKey(provider, key, prefs.remember);
            report('setup', provider);
            showChat();
        } catch (error) {
            showSetupError(error.message);
        } finally {
            $('save').disabled = false;
            $('save').textContent = 'Save and chat';
        }
    }

    // --- views --------------------------------------------------------------------------

    const ready = () => Boolean(prefs.provider && PROVIDERS[prefs.provider] && prefs.models[prefs.provider] && getKey(prefs.provider));

    function show(view) {
        ['loading', 'unavailable', 'setup', 'chat'].forEach((id) => { $(id).hidden = id !== view; });
        $('new-chat').hidden = view !== 'chat';
        $('open-settings').hidden = view !== 'chat';
    }

    function showChat() {
        $('model-name').textContent = `Model: ${prefs.models[prefs.provider]}.`;
        renderConversation();
        show('chat');
        focusOnDesktop($('input'));
    }

    function showUnavailable(message) {
        $('unavailable').textContent = message;
        show('unavailable');
    }

    // --- the wiki page around the chat --------------------------------------------------

    window.addEventListener('message', (event) => {
        if (!config || event.source !== window.parent || !config.embed_origins.includes(event.origin)) return;
        const data = event.data;
        if (!data || data.type !== 'vdw-chat-page') return;
        parentOrigin = event.origin;
        page = {title: String(data.title || ''), url: String(data.url || ''), slug: String(data.slug || '')};
        if (!$('chat').hidden && !history.length && !running) renderConversation();  // adds "Summarize this page"
    });

    // --- start --------------------------------------------------------------------------

    $('setup').addEventListener('submit', saveSetup);
    document.querySelectorAll('input[name="provider"]').forEach((radio) => radio.addEventListener('change', showProvider));
    $('key').addEventListener('input', () => { $('model-row').hidden = true; });
    $('cancel-setup').addEventListener('click', showChat);
    $('forget').addEventListener('click', () => {
        forgetKey(selectedProvider());
        showProvider();
        $('cancel-setup').hidden = !ready();
    });
    $('open-settings').addEventListener('click', showSetup);
    $('new-chat').addEventListener('click', () => {
        history = [];
        saveHistory();
        renderConversation();
        focusOnDesktop($('input'));
    });
    $('close').addEventListener('click', () => window.parent.postMessage({type: 'vdw-chat-close'}, parentOrigin || '*'));
    $('composer').addEventListener('submit', (event) => {
        event.preventDefault();
        if (running) running.abort(); else ask($('input').value);
    });
    $('input').addEventListener('keydown', (event) => {
        if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            if (!running) ask($('input').value);
        }
    });

    fetch('config.json').then((response) => {
        if (!response.ok) throw new Error('config');
        return response.json();
    }).then((loaded) => {
        config = loaded;
        if (!config.enabled) { showUnavailable('The AI chat is switched off at the moment.'); return; }
        $('close').hidden = !embedded;
        if (ready()) showChat(); else showSetup();
        // Ask the wiki page which page this is. The message holds nothing private; the answer is
        // only accepted from the wiki's own addresses (see the listener above).
        if (embedded) window.parent.postMessage({type: 'vdw-chat-ready'}, '*');
    }).catch(() => showUnavailable('The AI chat could not be loaded. Please try again later.'));
})();
