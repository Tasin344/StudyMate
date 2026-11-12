// JSON calls for the account pages.
//
// Unlike API.request (lib/api.js) this keeps the response body of a failed
// call, so forms can show the server's field errors (password validators,
// "type DELETE", ...) next to the right input, and it never redirects on a
// 401 - the public pages (forgot / reset / verify) must stay where they are.
import { API } from '../lib/api';
import { t } from '../lib/i18n';

export class ApiError extends Error {
    constructor(message, status, data) {
        super(message);
        this.status = status;
        this.data = data || {};
    }
}

function messageOf(data, res) {
    if (res.status === 429) return (data && data.error && data.error.message) || t('http.tooManyAttemptsPleaseWait');
    if (data && data.error && data.error.message) return data.error.message;
    if (data && data.detail) return data.detail;
    return res.statusText || t('common.somethingWentWrong');
}

export async function call(method, path, body) {
    const headers = { Accept: 'application/json' };
    if (body !== undefined) headers['Content-Type'] = 'application/json';
    if (API.token) headers.Authorization = 'Token ' + API.token;
    const csrf = API.getCsrf();
    if (csrf && method !== 'GET') headers['X-CSRFToken'] = csrf;
    const res = await fetch(API.base + path, {
        method, headers, credentials: 'include',
        body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    const data = res.status === 204 ? null : await res.json().catch(() => null);
    if (!res.ok) throw new ApiError(messageOf(data, res), res.status, data);
    return data;
}

// { field: 'first message' } from a validation error body.
export function fieldErrors(err) {
    const out = {};
    const data = (err && err.data) || {};
    Object.entries(data).forEach(([key, value]) => {
        if (key === 'error') return;
        const first = Array.isArray(value) ? value[0] : value;
        if (typeof first === 'string') out[key] = first;
    });
    return out;
}

// Show a toast once the UI host of the next screen has mounted (signing out
// swaps the whole tree, and the old host takes its toast handle with it).
export function toastAfterRender(ui, message, kind = 'success') {
    setTimeout(() => ui.toast(message, kind), 150);
}
