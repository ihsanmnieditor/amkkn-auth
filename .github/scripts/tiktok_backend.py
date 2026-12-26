#!/usr/bin/env python3
"""Backend TikTok AMK KN AP-AI Office (berjalan dalam GitHub Actions sahaja).

Rahsia (GitHub Actions secrets, tidak pernah dicetak):
  TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET  -> kunci app TikTok
  TIKTOK_REFRESH_TOKEN                      -> disimpan/dikemas kini oleh skrip ini melalui `gh secret set`
  GH_PAT                                    -> token GitHub (repo ini sahaja, Secrets: read & write) untuk kemas kini secret
Perintah:
  connect <fail-kod>   tukar kod OAuth -> token; simpan refresh token; tulis data/status.json (nama & avatar)
  send <id>            hantar antrian/<id> ke Inbox TikTok (video.upload, draf foto)
  publish <id> <pilihan.json>  Direct Post (video.publish) dengan pilihan yang admin tetapkan di skrin Post to TikTok
  creator              kemas kini data/creator.json (creator_info)
  send-pending         hantar semua item antrian yang `hantar: true` dan belum dihantar, kemudian semak-terbit
  semak-terbit         draf inbox yang sudah di-Post oleh Ketua dari app → status PUBLISH_COMPLETE + pautan hantaran
                       (status/fetch dengan publish_id; skop video.upload sedia ada; tiada skop baharu)
  disconnect           tarik balik akses (revoke) dan kosongkan status
"""
import json, os, subprocess, sys, time, urllib.request, urllib.parse, datetime

API = 'https://open.tiktokapis.com'
SITE = 'https://ihsanmnieditor.github.io/amkkn-auth'
REDIRECT = f'{SITE}/tiktok/callback/'
KEY = os.environ.get('TIKTOK_CLIENT_KEY', '')
SECRET = os.environ.get('TIKTOK_CLIENT_SECRET', '')
REPO = os.environ.get('GITHUB_REPOSITORY', 'ihsanmnieditor/amkkn-auth')
AKAUN = os.environ.get('TIKTOK_HANDLE') or 'amk_kualanerus'  # untuk pautan hantaran https://www.tiktok.com/@<akaun>/photo/<id>
HARI_SEMAK = 14  # draf inbox disemak sehingga 14 hari selepas dihantar
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
kini = lambda: datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')


def http(url, data=None, token=None, form=False):
    h = {}
    if token: h['Authorization'] = f'Bearer {token}'
    body = None
    if data is not None:
        if form: body = urllib.parse.urlencode(data).encode(); h['Content-Type'] = 'application/x-www-form-urlencoded'
        else: body = json.dumps(data).encode(); h['Content-Type'] = 'application/json; charset=UTF-8'
    req = urllib.request.Request(url, data=body, headers=h, method='POST' if body is not None else 'GET')
    try:
        with urllib.request.urlopen(req, timeout=60) as r: return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try: return json.loads(e.read().decode())
        except Exception: return {'error': {'code': str(e.code)}}


def simpan_secret(nama, nilai):
    if not os.environ.get('GH_PAT'): sys.exit('GH_PAT tiada: tidak boleh simpan token.')
    subprocess.run(['gh', 'secret', 'set', nama, '--repo', REPO, '--body', nilai], check=True,
                   env={**os.environ, 'GH_TOKEN': os.environ['GH_PAT']}, stdout=subprocess.DEVNULL)


def tulis(rel, d):
    p = os.path.join(ROOT, rel); os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(d, open(p, 'w'), ensure_ascii=False, indent=1)


def baca(rel, lalai=None):
    try: return json.load(open(os.path.join(ROOT, rel)))
    except Exception: return lalai


def perlu_kunci():
    if not KEY or not SECRET: sys.exit('TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET belum ditetapkan dalam GitHub secrets.')


def token_akses():
    perlu_kunci()
    rt = os.environ.get('TIKTOK_REFRESH_TOKEN')
    if not rt or rt == 'disconnected': sys.exit('Belum disambungkan: sila Connect TikTok dahulu.')
    r = http(f'{API}/v2/oauth/token/', {'client_key': KEY, 'client_secret': SECRET, 'grant_type': 'refresh_token',
                                         'refresh_token': rt}, form=True)
    if 'access_token' not in r: sys.exit(f"Gagal perbaharui token: {(r.get('error') or r)}")
    if r.get('refresh_token') and r['refresh_token'] != rt: simpan_secret('TIKTOK_REFRESH_TOKEN', r['refresh_token'])
    return r['access_token']


def creator(akses=None):
    akses = akses or token_akses()
    c = http(f'{API}/v2/post/publish/creator_info/query/', {}, token=akses).get('data') or {}
    if c: tulis('data/creator.json', {k: c.get(k) for k in ('creator_avatar_url', 'creator_username', 'creator_nickname',
        'privacy_level_options', 'comment_disabled', 'duet_disabled', 'stitch_disabled', 'max_video_post_duration_sec')} | {'dikemas': kini()})
    return c


def connect(fail_kod):
    perlu_kunci()
    kod = open(fail_kod).read().strip()
    r = http(f'{API}/v2/oauth/token/', {'client_key': KEY, 'client_secret': SECRET, 'code': kod,
                                         'grant_type': 'authorization_code', 'redirect_uri': REDIRECT}, form=True)
    if 'access_token' not in r: sys.exit(f"Gagal sambung: {r.get('error_description') or r.get('error') or 'ralat'}")
    simpan_secret('TIKTOK_REFRESH_TOKEN', r['refresh_token'])
    u = ((http(f'{API}/v2/user/info/?fields=open_id,display_name,avatar_url', token=r['access_token']).get('data') or {}).get('user') or {})
    tulis('data/status.json', {'connected': True, 'display_name': u.get('display_name'), 'avatar_url': u.get('avatar_url'),
                               'scope': r.get('scope'), 'connected_at': kini()})
    if 'video.publish' in (r.get('scope') or ''): creator(r['access_token'])
    print(f"Connected as {u.get('display_name')}")


def tunggu_gambar(url, had=300):
    import urllib.request
    mula = time.time()
    while time.time() - mula < had:
        try:
            req = urllib.request.Request(url, method='HEAD')
            with urllib.request.urlopen(req, timeout=20) as r:
                if r.status == 200: time.sleep(10); return True
        except Exception: pass
        time.sleep(15)
    return False


def send(pid, akses=None):
    item = baca(f'antrian/{pid}/post.json')
    if not item: sys.exit(f'Tiada item antrian {pid}')
    if item.get('status') in ('SEND_TO_USER_INBOX', 'PUBLISH_COMPLETE'): print(f'{pid}: sudah dihantar'); return
    akses = akses or token_akses()
    if item.get('video_url'):  # video penerangan Ketua: draf video ke inbox TikTok
        tunggu_gambar(item['video_url'])
        r = http(f'{API}/v2/post/publish/inbox/video/init/', {'source_info': {'source': 'PULL_FROM_URL', 'video_url': item['video_url']}}, token=akses)
    else:
        gambar = f"{SITE}/antrian/{pid}/{item.get('gambar') or 'poster.jpg'}"
        tunggu_gambar(gambar)  # GitHub Pages perlu ~1-2 minit untuk siarkan gambar baharu; elak photo_pull_failed
        badan = {'media_type': 'PHOTO', 'post_mode': 'MEDIA_UPLOAD',
                 'post_info': {'title': (item.get('tajuk') or '')[:90], 'description': (item.get('kapsyen') or '')[:4000]},
                 'source_info': {'source': 'PULL_FROM_URL', 'photo_cover_index': 0, 'photo_images': [gambar]}}
        r = http(f'{API}/v2/post/publish/content/init/', badan, token=akses)
    pub = (r.get('data') or {}).get('publish_id')
    st = {'status': 'FAILED', 'fail_reason': (r.get('error') or {}).get('code')}
    if pub:
        for _ in range(60 if item.get('video_url') else 20):
            st = (http(f'{API}/v2/post/publish/status/fetch/', {'publish_id': pub}, token=akses).get('data') or {})
            if st.get('status') in ('SEND_TO_USER_INBOX', 'PUBLISH_COMPLETE', 'FAILED'): break
            time.sleep(3)
    item.update(status=st.get('status'), ralat=st.get('fail_reason'), dihantar_pada=kini(), publish_id=pub)
    tulis(f'antrian/{pid}/post.json', item); indeks()
    print(f"{pid}: {st.get('status')}")
    if st.get('status') == 'FAILED': sys.exit(1)


def publish(pid, fail_pilihan):
    item = baca(f'antrian/{pid}/post.json')
    if not item: sys.exit(f'Tiada item antrian {pid}')
    o = json.load(open(fail_pilihan))
    akses = token_akses(); c = creator(akses)
    pilihan = c.get('privacy_level_options') or []
    if o.get('privacy') not in pilihan: sys.exit('Privacy level not allowed for this account. Choose again on the dashboard.')
    if o.get('branded') and o['privacy'] == 'SELF_ONLY': sys.exit('Branded content cannot be private.')
    gambar = f"{SITE}/antrian/{pid}/{item.get('gambar', 'poster.jpg')}"
    info = {'title': (o.get('title') or item.get('tajuk') or '')[:90], 'description': (o.get('caption') or item.get('kapsyen') or '')[:4000],
            'privacy_level': o['privacy'], 'disable_comment': not o.get('comment', False) or bool(c.get('comment_disabled')),
            'auto_add_music': True, 'brand_content_toggle': bool(o.get('branded')), 'brand_organic_toggle': bool(o.get('your_brand'))}
    r = http(f'{API}/v2/post/publish/content/init/', {'media_type': 'PHOTO', 'post_mode': 'DIRECT_POST', 'post_info': info,
             'source_info': {'source': 'PULL_FROM_URL', 'photo_cover_index': 0, 'photo_images': [gambar]}}, token=akses)
    pub = (r.get('data') or {}).get('publish_id')
    st = {'status': 'FAILED', 'fail_reason': (r.get('error') or {}).get('code')}
    if pub:
        for _ in range(60 if item.get('video_url') else 20):
            st = (http(f'{API}/v2/post/publish/status/fetch/', {'publish_id': pub}, token=akses).get('data') or {})
            if st.get('status') in ('PUBLISH_COMPLETE', 'FAILED'): break
            time.sleep(3)
    item.update(status=st.get('status'), ralat=st.get('fail_reason'), dihantar_pada=kini(), mod='direct', privasi=o['privacy'])
    tulis(f'antrian/{pid}/post.json', item); indeks()
    print(f"{pid}: {st.get('status')}")
    if st.get('status') == 'FAILED': sys.exit(1)


def pautan(item, post_id):
    return f"https://www.tiktok.com/@{AKAUN}/{'video' if item.get('video_url') else 'photo'}/{post_id}"


def semak_terbit(akses=None):
    """Draf inbox: selepas Ketua tekan Post dalam app, status/fetch → PUBLISH_COMPLETE; ID hantaran awam
    (publicaly_available_post_id) dipulangkan selepas moderasi TikTok. Rekod status + pautan dalam post.json."""
    had = time.time() - HARI_SEMAK * 86400
    n = 0
    for pid in sorted(os.listdir(os.path.join(ROOT, 'antrian'))):
        it = baca(f'antrian/{pid}/post.json')
        if not it or not it.get('publish_id') or it.get('post_id'): continue
        if it.get('status') not in ('SEND_TO_USER_INBOX', 'PUBLISH_COMPLETE'): continue
        try: dihantar = datetime.datetime.strptime(it.get('dihantar_pada') or '', '%Y-%m-%dT%H:%M:%SZ').replace(tzinfo=datetime.timezone.utc).timestamp()
        except ValueError: continue
        if dihantar < had: continue
        akses = akses or token_akses()
        st = (http(f'{API}/v2/post/publish/status/fetch/', {'publish_id': it['publish_id']}, token=akses).get('data') or {})
        s = st.get('status')
        if s == 'PUBLISH_COMPLETE':
            ids = st.get('publicaly_available_post_id') or []
            ubah = {'status': s}
            if it.get('status') != s: ubah['diterbitkan_pada'] = kini()
            if ids: ubah.update(post_id=str(ids[0]), url=pautan(it, ids[0]))
            if any(it.get(k) != v for k, v in ubah.items()):
                it.update(ubah); tulis(f'antrian/{pid}/post.json', it); n += 1
                print(f"{pid}: {s} {ubah.get('url') or '(menunggu moderasi TikTok untuk pautan)'}")
        elif s == 'FAILED' and it.get('status') != 'FAILED':
            it.update(status='FAILED', ralat=st.get('fail_reason')); tulis(f'antrian/{pid}/post.json', it); n += 1
            print(f'{pid}: FAILED {st.get("fail_reason")}')
    if n: indeks()
    print(f'semak-terbit: {n} dikemas kini')
    return akses


def send_pending():
    akses = None
    for pid in sorted(os.listdir(os.path.join(ROOT, 'antrian'))):
        it = baca(f'antrian/{pid}/post.json')
        if it and it.get('hantar') and (not it.get('status') or (it.get('status') == 'FAILED' and it.get('ralat') in ('photo_pull_failed', 'app_version_check_failed') and not it.get('cuba_semula'))):
            if it.get('status') == 'FAILED': it['cuba_semula'] = True; tulis(f'antrian/{pid}/post.json', it)
            akses = akses or token_akses(); send(pid, akses)
    indeks()
    semak_terbit(akses)


def indeks():
    out = []
    d = os.path.join(ROOT, 'antrian')
    for pid in sorted(os.listdir(d), reverse=True):
        it = baca(f'antrian/{pid}/post.json')
        if it: out.append({'id': pid, **{k: it.get(k) for k in ('tajuk', 'kapsyen', 'gambar', 'status', 'dihantar_pada', 'diluluskan_pada', 'mod', 'privasi', 'diterbitkan_pada', 'url')}})
    tulis('antrian/index.json', out)


def disconnect():
    rt = os.environ.get('TIKTOK_REFRESH_TOKEN')
    if rt and rt != 'disconnected':
        try:
            akses = token_akses()
            http(f'{API}/v2/oauth/revoke/', {'client_key': KEY, 'client_secret': SECRET, 'token': akses}, form=True)
        except SystemExit: pass
        simpan_secret('TIKTOK_REFRESH_TOKEN', 'disconnected')
    tulis('data/status.json', {'connected': False, 'disconnected_at': kini()}); tulis('data/creator.json', {})
    print('Disconnected')


if __name__ == '__main__':
    c = sys.argv[1]
    {'connect': lambda: connect(sys.argv[2]), 'send': lambda: send(sys.argv[2]), 'send-pending': send_pending,
     'publish': lambda: publish(sys.argv[2], sys.argv[3]), 'creator': creator,
     'disconnect': disconnect, 'index': indeks, 'semak-terbit': semak_terbit}[c]()
