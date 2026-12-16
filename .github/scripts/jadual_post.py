#!/usr/bin/env python3
"""Penjadual posting AMK KN (GitHub Actions). Hafsah | Pengurus Posting ialah pemilik aliran ini.

Pejabat AI menulis jadual/<id>/post.json bila Ketua tekan Luluskan / Post sekarang / tukar jadual
(melalui connector GitHub). Poster diambil dari repo peribadi aiteam.amkkn (poster_fail, poster_ref) pada masa
posting sahaja (secret AITEAM_PAT, Contents: read), supaya poster belum lulus tidak masuk repo awam ini.
Skrip ini berjalan setiap 5 minit (dan sebaik post.json berubah) dan menerbitkan post yang sudah tiba masanya:
  Facebook, Instagram, Threads  -> Graph API (secrets META_PAGE_TOKEN, META_IG_TOKEN, META_THREADS_TOKEN)
  TikTok                        -> draf ke inbox (antrian/<id>/, dihantar oleh tiktok_backend.py dalam job yang sama)
  X                             -> manual (peringatan melalui isu GitHub)

post.json: {id, tajuk, platform[], masa_terbit (ISO UTC), sekarang, kapsyen, kapsyen_fb, thread[], komen_pertama,
            topik_threads, tajuk_tiktok, kapsyen_tiktok, poster_fail, poster_ref, tanpa_poster, video_url, batal, status,
            hasil{}, pautan{}, diterbitkan_pada}
status: null (menunggu) | BERJAYA | SEBAHAGIAN | GAGAL | TERLEPAS | DIBATAL

Perintah: python3 jadual_post.py [--dry-run]   -> cetak JSON ringkasan; tulis peringatan ke /tmp/peringatan.md
"""
import datetime, io, json, os, shutil, subprocess, sys, time, urllib.parse, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meta_post as M  # noqa: E402
import karusel_meta as K  # noqa: E402  (karusel: FB multi-foto, IG & Threads CAROUSEL)

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LEWAT_MAKS = datetime.timedelta(hours=3)       # lebih lewat daripada ini: TERLEPAS, Ketua tetapkan semula
AKHIR = {'BERJAYA', 'SEBAHAGIAN', 'GAGAL', 'TERLEPAS', 'DIBATAL'}
UTC = datetime.timezone.utc
kini = lambda: datetime.datetime.now(UTC)
iso = lambda d: d.strftime('%Y-%m-%dT%H:%M:%SZ')


def baca(p):
    try: return json.load(open(p))
    except Exception: return None


def tulis(p, d):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    json.dump(d, open(p, 'w'), ensure_ascii=False, indent=1)


def masa(s):
    return datetime.datetime.fromisoformat(s.replace('Z', '+00:00')) if s else None


SUMBER = 'ihsanmnieditor/aiteam.amkkn'


SITE = 'https://ihsanmnieditor.github.io/amkkn-auth'


def git(*a, check=True):
    return subprocess.run(['git', *a], cwd=ROOT, capture_output=True, text=True, check=check)


def poster_awam(t, d):
    """Commit poster.jpg ke repo awam ini (jadual/<id>/poster.jpg) dan tunggu GitHub Pages menyiarkannya.
    Pulang (url, None) atau (None, ralat). Instagram & Threads perlukan URL imej awam ini."""
    rel = os.path.relpath(os.path.join(d, 'poster.jpg'), ROOT).replace(os.sep, '/')
    try:
        git('add', rel)
        if git('diff', '--cached', '--quiet', check=False).returncode != 0:
            git('-c', 'user.name=amkkn-penjadual', '-c', 'user.email=actions@users.noreply.github.com',
                'commit', '-qm', f"Penjadual: poster {t['id']}")
            for _ in range(4):
                if git('push', '-q', check=False).returncode == 0: break
                git('pull', '-q', '--rebase', '--autostash', check=False)
            else:
                return None, 'poster gagal di-push ke GitHub (cuba semula dalam 5 minit)'
    except Exception as e:
        return None, f'git poster: {str(e)[:300]}'
    url = f"{SITE}/{rel}"
    mula = time.time()
    while time.time() - mula < 360:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method='HEAD'), timeout=20) as r:
                if r.status == 200: return url, None
        except Exception: pass
        time.sleep(15)
    return None, 'poster belum boleh diakses di GitHub Pages (lebih 6 minit)'


def senarai_poster_jauh(t, tok):
    """Laluan PNG poster dalam repo peribadi, mengikut urutan slaid.
    - `poster_fails` (senarai) jika ada.
    - `poster_fail` bernama 01-... = karusel: semua PNG dalam folder itu (kecuali pratonton), mengikut nama.
    - lain: satu poster sahaja."""
    if t.get('poster_fails'): return list(t['poster_fails'])
    path = t.get('poster_fail')
    if not path: return []
    if not os.path.basename(path).startswith('01-'): return [path]
    folder = os.path.dirname(path)
    url = f"https://api.github.com/repos/{SUMBER}/contents/{urllib.parse.quote(folder)}?ref={urllib.parse.quote(t.get('poster_ref') or 'main')}"
    req = urllib.request.Request(url, headers={'Authorization': f'Bearer {tok}', 'Accept': 'application/vnd.github+json'})
    items = json.load(urllib.request.urlopen(req, timeout=60))
    return [i['path'] for i in sorted(items, key=lambda i: i['name'])
            if i.get('type') == 'file' and i['name'].lower().endswith('.png') and not i['name'].startswith('pratonton')]


def ambil_poster(t, d):
    """Muat turun semua poster tugasan ke jadual/<id>/poster_<n>.jpg (poster.jpg = pertama).
    Pulang senarai fail tempatan ([] jika post teks/video), atau None jika gagal (cuba semula dalam 5 minit).
    Karusel: jika SATU slaid gagal, tiada yang diterbitkan (tiada karusel separuh)."""
    if t.get('tanpa_poster') or t.get('video_url'): return []
    tok = os.environ.get('AITEAM_PAT')
    if not tok: return None
    try: senarai = senarai_poster_jauh(t, tok)
    except Exception as e:
        print('senarai poster gagal:', t.get('id'), str(e)[:200], file=sys.stderr); return None
    if not senarai: return None
    if len(senarai) > 10: print('karusel melebihi 10 imej:', t.get('id'), file=sys.stderr); return None
    tempatan = []
    for i, path in enumerate(senarai):
        f = os.path.join(d, f'poster_{i}.jpg'); tempatan.append(f)
        if os.path.exists(f): continue
        url = f"https://api.github.com/repos/{SUMBER}/contents/{urllib.parse.quote(path)}?ref={urllib.parse.quote(t.get('poster_ref') or 'main')}"
        req = urllib.request.Request(url, headers={'Authorization': f'Bearer {tok}', 'Accept': 'application/vnd.github.raw'})
        try:
            data = urllib.request.urlopen(req, timeout=60).read()
            from PIL import Image
            Image.open(io.BytesIO(data)).convert('RGB').save(f, 'JPEG', quality=92, optimize=True)
        except Exception as e:
            print('poster gagal:', t.get('id'), path, str(e)[:200], file=sys.stderr); return None
    shutil.copyfile(tempatan[0], os.path.join(d, 'poster.jpg'))
    return tempatan


def poster_awam_banyak(t, d, tempatan):
    """Commit SEMUA poster slaid (jadual/<id>/poster_<n>.jpg) dalam satu commit, tunggu GitHub Pages siarkan semuanya.
    Pulang (senarai_url, None) atau (None, ralat)."""
    rels = [os.path.relpath(f, ROOT).replace(os.sep, '/') for f in tempatan]
    try:
        git('add', *rels)
        if git('diff', '--cached', '--quiet', check=False).returncode != 0:
            git('-c', 'user.name=amkkn-penjadual', '-c', 'user.email=actions@users.noreply.github.com',
                'commit', '-qm', f"Penjadual: poster {t['id']} ({len(rels)} slaid)")
            for _ in range(4):
                if git('push', '-q', check=False).returncode == 0: break
                git('pull', '-q', '--rebase', '--autostash', check=False)
            else:
                return None, 'poster gagal di-push ke GitHub (cuba semula dalam 5 minit)'
    except Exception as e:
        return None, f'git poster: {str(e)[:300]}'
    urls = [f"{SITE}/{r}" for r in rels]
    belum, mula = list(urls), time.time()
    while belum and time.time() - mula < 360:
        belum = [u for u in belum if not siar(u)]
        if belum: time.sleep(15)
    if belum: return None, 'poster belum boleh diakses di GitHub Pages (lebih 6 minit)'
    return urls, None


def siar(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, method='HEAD'), timeout=20) as r:
            return r.status == 200
    except Exception:
        return False


def tunggu_video(url, had=420):
    """Pastikan URL video awam (GitHub Pages) boleh diakses sebelum Meta/TikTok menariknya. Pulang ralat atau None."""
    mula = time.time()
    while time.time() - mula < had:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method='HEAD'), timeout=20) as r:
                if r.status == 200: return None
        except Exception: pass
        time.sleep(15)
    return f'video belum boleh diakses (lebih {had // 60} minit): {url}'


def antri_tiktok(pid, t, d):
    """Sediakan draf TikTok dalam antrian/<pid>/ (tiktok_backend.py send <pid> menghantarnya)."""
    a = os.path.join(ROOT, 'antrian', pid); os.makedirs(a, exist_ok=True)
    lama = baca(os.path.join(a, 'post.json')) or {}
    if lama.get('status') in ('SEND_TO_USER_INBOX', 'PUBLISH_COMPLETE'): return 'sudah'
    vu = t.get('video_url')
    poster = os.path.join(d, 'poster.jpg')
    if not vu:
        if not os.path.exists(poster): return 'tiada_poster'
        shutil.copyfile(poster, os.path.join(a, 'poster.jpg'))
    tulis(os.path.join(a, 'post.json'), {
        'tajuk': (t.get('tajuk_tiktok') or t.get('tajuk') or '')[:90],
        'kapsyen': (t.get('kapsyen_tiktok') or t.get('kapsyen_fb') or t.get('kapsyen') or '')[:2200],
        'gambar': None if vu else 'poster.jpg', 'video_url': vu or None, 'diluluskan_pada': t.get('diluluskan_pada'),
        'hantar': True, 'status': None, 'ralat': None})
    return 'antri'


def terbit(t, d, dry):
    plat = t.get('platform') or []
    sudah = t.get('pautan') or {}
    hasil = dict(t.get('hasil') or {})
    jpegs = []  # poster_0.jpg, poster_1.jpg ... mengikut susunan slaid (karusel)
    while os.path.exists(os.path.join(d, f'poster_{len(jpegs)}.jpg')):
        jpegs.append(open(os.path.join(d, f'poster_{len(jpegs)}.jpg'), 'rb').read())
    if not jpegs and os.path.exists(os.path.join(d, 'poster.jpg')):
        jpegs = [open(os.path.join(d, 'poster.jpg'), 'rb').read()]
    jpeg = jpegs[0] if jpegs else None
    meta = [p for p in ('facebook', 'instagram', 'threads') if p in plat and p not in sudah]
    if dry:
        return {'dry_run': True, 'meta': meta, 'poster': bool(jpeg), 'video_url': t.get('video_url'), 'tiktok': 'tiktok' in plat, 'x': 'x' in plat}, sudah
    vu = t.get('video_url')
    if vu and meta:
        ralat_v = tunggu_video(vu)
        if ralat_v:
            for p in meta: hasil[p] = {'ok': False, 'ralat': ralat_v}
            meta = []
    if vu and meta:  # post video: FB video, IG Reels, Threads video (tiada poster)
        if 'facebook' in meta:
            try: hasil['facebook'] = M.post_facebook_video(t, vu)
            except Exception as e: hasil['facebook'] = {'ok': False, 'ralat': str(e)[:400]}
        if 'instagram' in meta:
            try: hasil['instagram'] = M.post_instagram(t, None, vu)
            except Exception as e: hasil['instagram'] = {'ok': False, 'ralat': str(e)[:400]}
        if 'threads' in meta:
            try: hasil['threads'] = M.post_threads(t, None, video_url=vu)
            except Exception as e: hasil['threads'] = {'ok': False, 'ralat': str(e)[:400]}
        meta = []
    fail = [os.path.join(d, f'poster_{i}.jpg') for i in range(len(jpegs))]
    if 'facebook' in meta:
        try:
            fb, _ = K.facebook(M, t, jpegs) if len(jpegs) > 1 else M.post_facebook(t, jpeg); hasil['facebook'] = fb
        except Exception as e: hasil['facebook'] = {'ok': False, 'ralat': str(e)[:400]}
    if any(p in meta for p in ('instagram', 'threads')):
        if fail:
            try:
                urls, ralat = poster_awam_banyak(t, d, fail)   # URL awam GitHub Pages untuk setiap slaid
            except Exception as e:
                urls, ralat = [], f'poster awam: {str(e)[:300]}'
        else:
            urls, ralat = [], None
        if ralat:
            for p in ('instagram', 'threads'):
                if p in meta: hasil[p] = {'ok': False, 'ralat': ralat}
        else:
            karusel = len(urls) > 1
            if 'instagram' in meta:
                try: hasil['instagram'] = K.instagram(M, t, urls) if karusel else M.post_instagram(t, urls[0] if urls else None)
                except Exception as e: hasil['instagram'] = {'ok': False, 'ralat': str(e)[:400]}
            if 'threads' in meta:
                try: hasil['threads'] = K.threads(M, t, urls) if karusel else M.post_threads(t, urls[0] if urls else None)
                except Exception as e: hasil['threads'] = {'ok': False, 'ralat': str(e)[:400]}
    if 'tiktok' in plat and not (hasil.get('tiktok') or {}).get('ok'):
        try:
            st = antri_tiktok(t['id'], t, d)
            hasil['tiktok'] = {'ok': st in ('antri', 'sudah'), 'manual': True, 'nota': ('draf video ke inbox TikTok' if t.get('video_url') else 'draf ke inbox TikTok') if st != 'tiada_poster' else 'tiada poster.jpg'}
            if st == 'tiada_poster': hasil['tiktok']['ralat'] = 'tiada poster.jpg'
        except Exception as e:
            hasil['tiktok'] = {'ok': False, 'manual': True, 'ralat': f'draf TikTok gagal: {str(e)[:300]}'}
    if 'x' in plat: hasil['x'] = {'ok': False, 'manual': True, 'nota': 'X: post manual'}
    pautan = {**sudah, **{p: h['url'] for p, h in hasil.items() if p in ('facebook', 'instagram', 'threads') and h.get('ok') and h.get('url')}}
    return hasil, pautan


def peringatan(t, hasil):
    b = [f"## {t.get('tajuk', t['id'])}", '']
    for p in ('facebook', 'instagram', 'threads'):
        h = hasil.get(p)
        if h: b.append(f"- **{p}**: " + (f"berjaya {h.get('url', '')}" if h.get('ok') else f"GAGAL: {h.get('ralat', '')[:200]}"))
        k = (h or {}).get('komen')
        if k: b.append(f"  - komen pertama: " + ('berjaya' if k.get('ok') else f"GAGAL ({k.get('jenis', '')}): tampal manual"))
    if 'tiktok' in hasil:
        if (hasil['tiktok'] or {}).get('ok'):
            b.append(f"- **TikTok**: PERINGATAN: draf TikTok dah masuk inbox, sila post manual. Tajuk: {t.get('tajuk_tiktok') or t.get('tajuk', '')}")
        else:
            b.append(f"- **TikTok**: GAGAL menyediakan draf ({(hasil['tiktok'] or {}).get('ralat', 'sebab tidak diketahui')[:200]}). Guna alat/tiktok-antrian.py secara manual.")
    if 'x' in hasil:
        b += ['- **X**: PERINGATAN: post manual X. Teks thread:', '']
        for i, x in enumerate(t.get('thread') or [t.get('kapsyen', '')], 1): b += [f'{i}/', '```', x, '```']
    if t.get('komen_pertama'): b += ['', f"Komen pertama: {t['komen_pertama']}"]
    return '\n'.join(b)


def main():
    dry = '--dry-run' in sys.argv
    now = kini(); ringkas, nota, tiktok = [], [], []
    base = os.path.join(ROOT, 'jadual')
    for pid in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        d = os.path.join(base, pid); f = os.path.join(d, 'post.json'); t = baca(f)
        if not t or t.get('status') in AKHIR: continue
        t['id'] = t.get('id') or pid
        if t.get('batal'):
            t['status'] = 'DIBATAL'; t['dikemaskini'] = iso(now)
            if not dry: tulis(f, t)
            ringkas.append({'id': pid, 'status': 'DIBATAL'}); continue
        m = masa(t.get('masa_terbit'))
        if not t.get('sekarang') and (not m or now < m): continue
        if not t.get('sekarang') and now - m > LEWAT_MAKS:
            t.update(status='TERLEPAS', dikemaskini=iso(now), nota='Terlepas jadual lebih 3 jam; Ketua tetapkan semula di Bilik Fail.')
            if not dry: tulis(f, t)
            ringkas.append({'id': pid, 'status': 'TERLEPAS'}); nota.append(f"## {t.get('tajuk', pid)}\n\nTERLEPAS jadual ({t.get('masa_terbit')}). Tetapkan semula di Bilik Fail."); continue
        if not dry and ambil_poster(t, d) is None:
            if not t.get('menunggu_poster'):
                t['menunggu_poster'] = iso(now); tulis(f, t)
                nota.append(f"## {t.get('tajuk', pid)}\n\nPoster belum dapat diambil (semak secret AITEAM_PAT atau fail {t.get('poster_fail')}). Post ditahan; dicuba setiap 5 minit sehingga 3 jam.")
            continue
        try:
            hasil, pautan = terbit(t, d, dry)
        except Exception as e:
            # Ralat tak dijangka: rekod, jangan ulang automatik (elak post Meta berganda), teruskan post lain
            if not dry:
                t.update(status='GAGAL', dikemaskini=iso(now), ralat=f'penjadual: {str(e)[:400]}')
                tulis(f, t)
                nota.append(f"## {t.get('tajuk', pid)}\n\nGAGAL penjadual: {str(e)[:300]}. Semak dan post manual jika perlu.")
            ringkas.append({'id': pid, 'status': 'GAGAL'}); continue
        if dry: ringkas.append({'id': pid, **hasil}); continue
        meta = [p for p in ('facebook', 'instagram', 'threads') if p in (t.get('platform') or [])]
        ok = [p for p in meta if (hasil.get(p) or {}).get('ok') or p in pautan]
        tt_gagal = 'tiktok' in (t.get('platform') or []) and not (hasil.get('tiktok') or {}).get('ok')
        semua = len(ok) == len(meta) and not tt_gagal
        t.update(hasil=hasil, pautan=pautan, dikemaskini=iso(now),
                 status='BERJAYA' if semua else ('SEBAHAGIAN' if ok else 'GAGAL'))
        if ok: t['diterbitkan_pada'] = t.get('diterbitkan_pada') or iso(now)
        tulis(f, t)
        if (hasil.get('tiktok') or {}).get('ok'): tiktok.append(pid)
        ringkas.append({'id': pid, 'status': t['status'], 'pautan': pautan}); nota.append(peringatan(t, hasil))
    if nota and not dry: open('/tmp/peringatan.md', 'w').write('\n\n'.join(nota))
    if tiktok and not dry: open('/tmp/tiktok.txt', 'w').write('\n'.join(tiktok))
    print(json.dumps(ringkas, ensure_ascii=False))


if __name__ == '__main__':
    main()
