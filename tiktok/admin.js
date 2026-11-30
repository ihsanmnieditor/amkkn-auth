// AMK KN AP-AI Office: admin requests without leaving the page.
// The admin's own GitHub token (fine-grained: this repo only, Issues read/write) is kept ONLY in this
// device's browser storage (set once at /tiktok/admin/). It is never in the repo or sent anywhere except api.github.com.
// Without a token, requests fall back to the GitHub "new issue" page.
const REPO = 'ihsanmnieditor/amkkn-auth', API_GH = 'https://api.github.com/repos/' + REPO;
const KUNCI = 'amkkn_admin_token';
const Admin = {
  token() { try { return localStorage.getItem(KUNCI) || '' } catch (e) { return '' } },
  simpan(t) { try { t ? localStorage.setItem(KUNCI, t) : localStorage.removeItem(KUNCI) } catch (e) {} },
  ada() { return !!this.token() },
  pautanIsu(t, b) { return 'https://github.com/' + REPO + '/issues/new?' + new URLSearchParams({ title: t, body: b || 'Requested from AMK KN AP-AI Office dashboard.' }) },
  async gh(path, opt = {}) {
    const r = await fetch(path.startsWith('http') ? path : API_GH + path, { ...opt, cache: 'no-store',
      headers: { Authorization: 'Bearer ' + this.token(), Accept: opt.raw ? 'application/vnd.github.raw+json' : 'application/vnd.github+json', ...(opt.body ? { 'Content-Type': 'application/json' } : {}) } });
    if (!r.ok) throw new Error('GitHub ' + r.status);
    return opt.raw ? r.text() : r.json();
  },
  // Create the request, wait for the backend to finish (issue closed), return its reply text.
  async minta(tajuk, badan, onTunggu) {
    const isu = await this.gh('/issues', { method: 'POST', body: JSON.stringify({ title: tajuk, body: badan || 'Requested from AMK KN AP-AI Office dashboard.' }) });
    for (let i = 0; i < 60; i++) {
      await new Promise(r => setTimeout(r, 4000)); onTunggu && onTunggu(i);
      const s = await this.gh('/issues/' + isu.number);
      if (s.state === 'closed') {
        const k = await this.gh('/issues/' + isu.number + '/comments?per_page=5');
        return (k.length ? k[k.length - 1].body : '') || 'Done';
      }
    }
    throw new Error('Timed out');
  },
  // Fresh JSON straight from the repo (no wait for the website to rebuild) when a token is set.
  async json(rel) {
    if (this.ada()) { try { return JSON.parse(await this.gh('/contents/' + rel + '?ref=main', { raw: true })) } catch (e) {} }
    return (await fetch('/amkkn-auth/' + rel + '?t=' + Date.now(), { cache: 'no-store' })).json();
  }
};
