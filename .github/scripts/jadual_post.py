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
            topik_threads, tajuk_tiktok, kapsyen_tiktok, poster_fail, poster_ref, tanpa_poster, batal, status,
            hasil{}, pautan{}, diterbitkan_pada}
status: null (menunggu) | BERJAYA | SEBAHAGIAN | GAGAL | TERLEPAS | DIBATAL

Perintah: python3 jadual_post.py [--dry-run]   -> cetak JSON ringkasan; tulis peringatan ke /tmp/peringatan.md
"""
import datetime, io, json, os, shutil, subprocess, sys, time, urllib.parse, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meta_post as M  # noqa: E402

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


def ambil_poster(t, d):
    """Pastikan jadual/<id>/poster.jpg wujud. Pulang True jika ada (atau post teks sahaja)."""
    f = os.path.join(d, 'poster.jpg')
    if os.path.exists(f) or t.get('tanpa_poster'): return True
    path, tok = t.get('poster_fail'), os.environ.get('AITEAM_PAT')
    if not path or not tok: return False
    for cuba in dict.fromkeys([path, os.path.dirname(path) + '/poster.png']):
        url = f"https://api.github.com/repos/{SUMBER}/contents/{urllib.parse.quote(cuba)}?ref={urllib.parse.quote(t.get('poster_ref') or 'main')}"
        req = urllib.request.Request(url, headers={'Authorization': f'Bearer {tok}', 'Accept': 'application/vnd.github.raw'})
        try:
            data = urllib.request.urlopen(req, timeout=60).read()
            from PIL import Image
            Image.open(io.BytesIO(data)).convert('RGB').save(f, 'JPEG', quality=92, optimize=True)
            return True
        except Exception as e:
            print('poster gagal:', t.get('id'), cuba, str(e)[:200], file=sys.stderr)
    return False


def antri_tiktok(pid, t, d):
    """Sediakan draf TikTok dalam antrian/<pid>/ (tiktok_backend.py send <pid> menghantarnya)."""
    a = os.path.join(ROOT, 'antrian', pid); os.makedirs(a, exist_ok=True)
    lama = baca(os.path.join(a, 'post.json')) or {}
    if lama.get('status') in ('SEND_TO_USER_INBOX', 'PUBLISH_COMPLETE'): return 'sudah'
    poster = os.path.join(d, 'poster.jpg')
    if not os.path.exists(poster): return 'tiada_poster'
    shutil.copyfile(poster, os.path.join(a, 'poster.jpg'))
    tulis(os.path.join(a, 'post.json'), {
        'tajuk': (t.get('tajuk_tiktok') or t.get('tajuk') or '')[:90],
        'kapsyen': (t.get('kapsyen_tiktok') or t.get('kapsyen_fb') or t.get('kapsyen') or '')[:2200],
        'gambar': 'poster.jpg', 'video_url': None, 'diluluskan_pada': t.get('diluluskan_pada'),
        'hantar': True, 'status': None, 'ralat': None})
    return 'antri'


def terbit(t, d, dry):
    plat = t.get('platform') or []
    sudah = t.get('pautan') or {}
    hasil = dict(t.get('hasil') or {})
    jpeg = open(os.path.join(d, 'poster.jpg'), 'rb').read() if os.path.exists(os.path.join(d, 'poster.jpg')) else None
    meta = [p for p in ('facebook', 'instagram', 'threads') if p in plat and p not in sudah]
    if dry:
        return {'dry_run': True, 'meta': meta, 'poster': bool(jpeg), 'tiktok': 'tiktok' in plat, 'x': 'x' in plat}, sudah
    if 'facebook' in meta:
        try:
            fb, _ = M.post_facebook(t, jpeg); hasil['facebook'] = fb
        except Exception as e: hasil['facebook'] = {'ok': False, 'ralat': str(e)[:400]}
    if any(p in meta for p in ('instagram', 'threads')):
        if jpeg:
            url_gambar, ralat = poster_awam(t, d)
        else:
            url_gambar, ralat = None, None
        if ralat:
            for p in ('instagram', 'threads'):
                if p in meta: hasil[p] = {'ok': False, 'ralat': ralat}
        else:
            if 'instagram' in meta:
                try: hasil['instagram'] = M.post_instagram(t, url_gambar)
                except Exception as e: hasil['instagram'] = {'ok': False, 'ralat': str(e)[:400]}
            if 'threads' in meta:
                try: hasil['threads'] = M.post_threads(t, url_gambar)
                except Exception as e: hasil['threads'] = {'ok': False, 'ralat': str(e)[:400]}
    if 'tiktok' in plat and not (hasil.get('tiktok') or {}).get('ok'):
        st = antri_tiktok(t['id'], t, d)
        hasil['tiktok'] = {'ok': st in ('antri', 'sudah'), 'manual': True, 'nota': 'draf ke inbox TikTok' if st != 'tiada_poster' else 'tiada poster.jpg'}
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
        b.append(f"- **TikTok**: PERINGATAN: draf TikTok dah masuk inbox, sila post manual. Tajuk: {t.get('tajuk_tiktok') or t.get('tajuk', '')}")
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
        if not dry and not ambil_poster(t, d):
            if not t.get('menunggu_poster'):
                t['menunggu_poster'] = iso(now); tulis(f, t)
                nota.append(f"## {t.get('tajuk', pid)}\n\nPoster belum dapat diambil (semak secret AITEAM_PAT atau fail {t.get('poster_fail')}). Post ditahan; dicuba setiap 5 minit sehingga 3 jam.")
            continue
        hasil, pautan = terbit(t, d, dry)
        if dry: ringkas.append({'id': pid, **hasil}); continue
        meta = [p for p in ('facebook', 'instagram', 'threads') if p in (t.get('platform') or [])]
        ok = [p for p in meta if (hasil.get(p) or {}).get('ok') or p in pautan]
        t.update(hasil=hasil, pautan=pautan, dikemaskini=iso(now),
                 status='BERJAYA' if len(ok) == len(meta) else ('SEBAHAGIAN' if ok else ('GAGAL' if meta else 'BERJAYA')))
        if ok: t['diterbitkan_pada'] = t.get('diterbitkan_pada') or iso(now)
        tulis(f, t)
        if (hasil.get('tiktok') or {}).get('ok'): tiktok.append(pid)
        ringkas.append({'id': pid, 'status': t['status'], 'pautan': pautan}); nota.append(peringatan(t, hasil))
    if nota and not dry: open('/tmp/peringatan.md', 'w').write('\n\n'.join(nota))
    if tiktok and not dry: open('/tmp/tiktok.txt', 'w').write('\n'.join(tiktok))
    print(json.dumps(ringkas, ensure_ascii=False))


if __name__ == '__main__':
    main()
