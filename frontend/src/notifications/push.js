// Web push on this device: permission, PushManager subscription and the
// server-side registration.  Every function degrades gracefully: callers get
// a status string or an Error with a message that can be shown as is.
import { API } from '../lib/api';

export function pushSupport() {
    if (typeof window === 'undefined' || !('serviceWorker' in navigator) || !('PushManager' in window) || !('Notification' in window)) return 'unsupported';
    if (!window.isSecureContext) return 'insecure';
    return 'supported';
}

export function permissionState() {
    return 'Notification' in window ? Notification.permission : 'denied';
}

function base64UrlToBytes(value) {
    const padded = (value + '='.repeat((4 - (value.length % 4)) % 4)).replace(/-/g, '+').replace(/_/g, '/');
    const raw = window.atob(padded);
    return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

function sameKey(buffer, bytes) {
    if (!buffer) return false;
    const a = new Uint8Array(buffer);
    return a.length === bytes.length && a.every((v, i) => v === bytes[i]);
}

async function readyRegistration() {
    const timeout = new Promise((resolve) => setTimeout(() => resolve(null), 6000));
    const reg = await Promise.race([navigator.serviceWorker.ready, timeout]);
    if (!reg) throw new Error('The app worker is not active yet. Reload the page and try again.');
    return reg;
}

export async function currentSubscription() {
    if (pushSupport() !== 'supported') return null;
    try {
        const reg = await navigator.serviceWorker.getRegistration();
        return reg ? await reg.pushManager.getSubscription() : null;
    } catch (e) {
        return null;
    }
}

export async function serverPushConfig() {
    try {
        const data = await API.get('/notifications/push/public-key/');
        return data && data.enabled ? data.public_key : null;
    } catch (e) {
        return null;
    }
}

export async function enablePush() {
    const support = pushSupport();
    if (support === 'insecure') throw new Error('Push needs a secure (https) connection.');
    if (support !== 'supported') throw new Error('This browser does not support push notifications.');
    const publicKey = await serverPushConfig();
    if (!publicKey) throw new Error('Push notifications are not set up on this server yet.');
    const permission = await Notification.requestPermission();
    if (permission === 'denied') throw new Error('Notifications are blocked for this site. Allow them in your browser settings.');
    if (permission !== 'granted') throw new Error('Permission was not granted.');
    const reg = await readyRegistration();
    const appKey = base64UrlToBytes(publicKey);
    let sub = await reg.pushManager.getSubscription();
    if (sub && !sameKey(sub.options && sub.options.applicationServerKey, appKey)) {
        await sub.unsubscribe().catch(() => {});
        sub = null;
    }
    if (!sub) sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: appKey });
    await API.post('/notifications/push/subscribe/', sub.toJSON());
    return sub;
}

export async function disablePush() {
    const sub = await currentSubscription();
    if (!sub) return;
    const { endpoint } = sub;
    await sub.unsubscribe().catch(() => {});
    await API.post('/notifications/push/unsubscribe/', { endpoint });
}
