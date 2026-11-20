

// ─── API Client ────────────────────────────────────────────────────────────────
// An Error with the server's message (written for the student), its code and the HTTP status.
function apiError(err, res) {
    const failure = new Error(err?.error?.message || err?.detail || res.statusText);
    failure.code = err?.error?.code || null;
    failure.status = res.status;
    return failure;
}

export const API = {
    base: '/api',
    token: null,
    setToken(t) { this.token = t; },
    clearToken() { this.token = null; },
    getCsrf() {
        const m = document.cookie.match(/csrftoken=([^;]+)/);
        return m ? decodeURIComponent(m[1]) : null;
    },
    async request(method, path, body) {
        const headers = { 'Content-Type': 'application/json' };
        if (this.token) headers['Authorization'] = 'Token ' + this.token;
        const csrf = this.getCsrf();
        if (csrf && method !== 'GET') headers['X-CSRFToken'] = csrf;
        const res = await fetch(this.base + path, {
            method, headers,
            credentials: 'include',
            body: body ? JSON.stringify(body) : undefined,
        });
        if (res.status === 401) { this.clearToken(); window.location.hash = '#/login'; return null; }
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw apiError(err, res);
        }
        if (res.status === 204) return null;
        return res.json();
    },
    async upload(path, formData) {
        const headers = {};
        if (this.token) headers['Authorization'] = 'Token ' + this.token;
        const csrf = this.getCsrf();
        if (csrf) headers['X-CSRFToken'] = csrf;
        const res = await fetch(this.base + path, {
            method: 'POST', headers, credentials: 'include', body: formData,
        });
        if (res.status === 401) { this.clearToken(); window.location.hash = '#/login'; return null; }
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw apiError(err, res);
        }
        return res.json();
    },
    get(p) { return this.request('GET', p); },
    async patchForm(path, formData) {
        const headers = {};
        if (this.token) headers['Authorization'] = 'Token ' + this.token;
        const csrf = this.getCsrf();
        if (csrf) headers['X-CSRFToken'] = csrf;
        const res = await fetch(this.base + path, {
            method: 'PATCH', headers, credentials: 'include', body: formData,
        });
        if (res.status === 401) { this.clearToken(); window.location.hash = '#/login'; return null; }
        if (!res.ok) {
            const err = await res.json().catch(() => ({}));
            throw apiError(err, res);
        }
        return res.json();
    },
    post(p, b) { return this.request('POST', p, b); },
    patch(p, b) { return this.request('PATCH', p, b); },
    delete(p) { return this.request('DELETE', p); },
};

export const listOf = (d) => (Array.isArray(d) ? d : (d && Array.isArray(d.results) ? d.results : []));

// Fetch every page of a paginated list endpoint (bounded).
export async function getAll(path, maxPages = 10) {
    let url = path + (path.includes('?') ? '&' : '?') + 'page_size=100';
    let out = [];
    for (let i = 0; i < maxPages && url; i++) {
        const d = await API.get(url);
        if (Array.isArray(d)) return d;
        out = out.concat((d && d.results) || []);
        url = d && d.next ? d.next.replace(/^.*?\/api(?=\/)/, '') : null;
    }
    return out;
}
