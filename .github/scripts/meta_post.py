#!/usr/bin/env python3
"""Auto-post AMK Kuala Nerus: terbitkan SATU post yang sudah DILULUSKAN Ketua ke Facebook Page, Instagram dan Threads.

Hanya untuk tugasan berstatus `lulus` yang sudah sampai masa jadualnya (Ahmad/Hafsah menyemak sebelum memanggil).
Token tidak disimpan di sini: proksi rangkaian sesi menyuntik token ke graph.facebook.com / graph.threads.net.

Guna:
  python3 alat/auto-post.py <tugasan.json> [--poster poster.png] [--dry-run]

<tugasan.json> = dokumen `tasks/<id>` (kapsyen, thread, komen_pertama, platform). Poster: PNG tempatan
(lalai kandungan/poster/<id>/poster.png). Keluaran: JSON {platform: {ok, id, url, ralat}} di stdout.
X dan TikTok belum disambung: dilaporkan sebagai "manual".

Komen pertama (FB/IG): status SEBENAR dilaporkan berasingan daripada status post dalam setiap platform:
  {"facebook": {"ok": true, "id": ..., "url": ..., "komen": {"ok": false, "cubaan": 1, "jenis": "kebenaran", "ralat": "..."}}}
Ahmad/Hafsah MESTI menyimpan `komen` ke `tasks/<id>.komen_status` dan melapor ralat ke inbox Ketua. Ulang komen sahaja
(tanpa post semula, tanpa komen berganda): `python3 alat/auto-post.py <tugasan.json> --komen-sahaja` (tugasan `terbit`).
"""
import json, os, sys, time, io, argparse, urllib.request, urllib.parse, uuid

FB = 'https://graph.facebook.com/v21.0'
TH = 'https://graph.threads.net/v1.0'
PAGE_ID = '987857224408106'          # Facebook Page AMK Kuala Nerus
IG_ID = '17841476182840328'          # Instagram @amkkualanerus
# Token: dalam GitHub Actions dari secrets (META_PAGE_TOKEN, META_IG_TOKEN, META_THREADS_TOKEN);
# dalam sesi Claude, proksi menyuntik token (nilai "proxy-injected" diganti oleh proksi).
TOKEN = {'fb': os.environ.get('META_PAGE_TOKEN') or 'proxy-injected',
         'ig': os.environ.get('META_IG_TOKEN') or os.environ.get('META_PAGE_TOKEN') or 'proxy-injected',
         'th': os.environ.get('META_THREADS_TOKEN') or 'proxy-injected'}
AKTIF = {'p': 'fb'}  # platform semasa: token Graph untuk FB atau IG


def hdr(url):
    k = 'th' if url.startswith(TH) else AKTIF['p']
    return {'Authorization': f'Bearer {TOKEN[k]}'}


class RalatMeta(RuntimeError):
    """Ralat daripada Graph API; `.err` = badan ralat sebenar (kod, subkod, mesej, is_transient)."""
    def __init__(self, badan):
        super().__init__(badan[:400])
        try: self.err = json.loads(badan).get('error', {}) or {}
        except ValueError: self.err = {}


def panggil(url, data=None, files=None, method=None):
    if files:
        sempadan = uuid.uuid4().hex
        badan = io.BytesIO()
        for k, v in (data or {}).items():
            badan.write(f'--{sempadan}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
        for k, (nama, isi, jenis) in files.items():
            badan.write(f'--{sempadan}\r\nContent-Disposition: form-data; name="{k}"; filename="{nama}"\r\nContent-Type: {jenis}\r\n\r\n'.encode())
            badan.write(isi + b'\r\n')
        badan.write(f'--{sempadan}--\r\n'.encode())
        req = urllib.request.Request(url, data=badan.getvalue(), headers={**hdr(url), 'Content-Type': f'multipart/form-data; boundary={sempadan}'}, method='POST')
    elif data is not None:
        req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(), headers=hdr(url), method='POST')
    else:
        req = urllib.request.Request(url, headers=hdr(url), method=method or 'GET')
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise RalatMeta(e.read().decode())
    except (urllib.error.URLError, TimeoutError) as e:   # rangkaian: sementara, boleh dicuba semula
        raise RalatMeta(json.dumps({'error': {'message': f'rangkaian: {e}', 'is_transient': True}}))


def ke_jpeg(png):
    from PIL import Image
    im = Image.open(png).convert('RGB')
    out = io.BytesIO(); im.save(out, 'JPEG', quality=92, optimize=True)
    return out.getvalue()


TRANSIEN = {1, 2, 4, 17, 32, 341, 368, 613}          # ralat sementara Meta: boleh dicuba semula
BELUM_SEDIA = ('does not exist', 'cannot be found', 'not available', 'unsupported post request')


def jenis_ralat(e):
    """sementara | belum_sedia (objek belum kelihatan) | kebenaran | lain. Hanya dua yang pertama dicuba semula."""
    err = getattr(e, 'err', None) or {}
    kod, mesej = err.get('code'), (err.get('message') or str(e)).lower()
    if err.get('is_transient') or kod in TRANSIEN: return 'sementara'
    if kod in (10, 190) or (isinstance(kod, int) and 200 <= kod <= 299): return 'kebenaran'
    if any(x in mesej for x in BELUM_SEDIA) and kod in (100, 33, None): return 'belum_sedia'
    return 'lain'


def komen_sedia_ada(plat, objek_id, teks):
    """(id_komen | None, boleh_baca). Semak komen yang sama sudah wujud supaya cubaan semula tidak menggandakan komen.
    boleh_baca=False jika token tiada kebenaran baca komen (cth. Facebook: pages_read_user_content): pengesanan tidak pasti."""
    try:
        medan = 'text' if plat == 'instagram' else 'message'
        r = panggil(f'{FB}/{objek_id}/comments?fields={medan}&limit=50')
        for k in r.get('data') or []:
            if (k.get(medan) or '').strip() == teks.strip(): return k.get('id'), True
        return None, True
    except Exception:
        return None, False


def komen_pertama(plat, objek_id, teks, tunggu=(5, 12, 30)):
    """Hantar komen pertama dan pulangkan status SEBENAR: {ok, id, cubaan, jenis?, ralat?, nota?}. Tidak melempar ralat.
    Cuba semula hanya untuk ralat sementara / objek belum kelihatan; ralat kebenaran dan parameter tidak diulang.
    Sebelum setiap cubaan semula, komen sedia ada disemak (elak komen berganda). ok=True hanya jika Meta memulangkan ID komen."""
    if not (teks or '').strip(): return None
    st = {'ok': False, 'cubaan': 0}
    for i, jeda in enumerate(tunggu):
        time.sleep(jeda)
        st['cubaan'] = i + 1
        if i > 0:
            sedia, boleh_baca = komen_sedia_ada(plat, objek_id, teks)
            if sedia: return {'ok': True, 'id': sedia, 'cubaan': st['cubaan'], 'nota': 'komen sudah wujud; tidak dihantar semula'}
            if not boleh_baca and st.get('ralat', '').find('rangkaian:') >= 0:   # respons hilang + tidak boleh sahkan: elak komen berganda
                st['jenis'] = 'tidak_pasti'; st['nota'] = 'komen mungkin sudah dihantar; tidak diulang kerana token tidak boleh baca komen'; break
        try:
            r = panggil(f'{FB}/{objek_id}/comments', {'message': teks})
            if not r.get('id'): raise RalatMeta(json.dumps({'error': {'message': f'respons tanpa ID komen: {str(r)[:120]}'}}))
            return {'ok': True, 'id': r['id'], 'cubaan': st['cubaan']}
        except RuntimeError as e:
            st.update(ok=False, jenis=jenis_ralat(e), ralat=str(e)[:300])
            if st['jenis'] not in ('sementara', 'belum_sedia'): break
    return st


def post_facebook(t, jpeg):
    kap = t.get('kapsyen_fb') or t.get('kapsyen') or '\n\n'.join(t.get('thread') or [])  # Ketua: kapsyen FB berasingan
    if jpeg:
        r = panggil(f'{FB}/{PAGE_ID}/photos', {'caption': kap, 'published': 'true'}, {'source': ('poster.jpg', jpeg, 'image/jpeg')})
        pid, post_id = r.get('id'), r.get('post_id') or r.get('id')
    else:
        r = panggil(f'{FB}/{PAGE_ID}/feed', {'message': kap})
        pid, post_id = None, r['id']
    komen = komen_pertama('facebook', post_id, t.get('komen_pertama'))
    url_gambar = None
    if pid:  # URL CDN awam foto FB, untuk Instagram & Threads (perlukan image_url awam)
        imgs = panggil(f'{FB}/{pid}?fields=images').get('images') or []
        if imgs: url_gambar = max(imgs, key=lambda i: i.get('width', 0))['source']
    return {'ok': True, 'id': post_id, 'url': f'https://www.facebook.com/{post_id}', **({'komen': komen} if komen else {})}, url_gambar


def post_facebook_video(t, video_url):
    kap = t.get('kapsyen_fb') or t.get('kapsyen') or '\n\n'.join(t.get('thread') or [])
    r = panggil(f'{FB}/{PAGE_ID}/videos', {'file_url': video_url, 'description': kap, 'published': 'true'})
    vid = r['id']
    komen = komen_pertama('facebook', vid, t.get('komen_pertama'))
    return {'ok': True, 'id': vid, 'url': f'https://www.facebook.com/{PAGE_ID}/videos/{vid}', **({'komen': komen} if komen else {})}


def tunggu_siap(url_status, had=30):
    time.sleep(2)  # Threads/IG kadang-kadang belum kenal bekas yang baru dicipta
    for _ in range(had):
        try: s = panggil(url_status)
        except RuntimeError as e:
            if 'cannot be found' in str(e) or '"code":24' in str(e): time.sleep(3); continue
            raise
        if s.get('status_code') in ('FINISHED', None) or s.get('status') == 'FINISHED': return
        if s.get('status_code') == 'ERROR' or s.get('status') == 'ERROR': raise RuntimeError(f'bekas media gagal: {s}')
        time.sleep(3)


def post_instagram(t, url_gambar, video_url=None):
    AKTIF['p'] = 'ig'
    try: return _post_instagram(t, url_gambar, video_url)
    finally: AKTIF['p'] = 'fb'


def _post_instagram(t, url_gambar, video_url=None):
    if video_url:  # video penerangan: Reels
        c = panggil(f'{FB}/{IG_ID}/media', {'media_type': 'REELS', 'video_url': video_url, 'caption': t.get('kapsyen', ''), 'share_to_feed': 'true'})['id']
        tunggu_siap(f'{FB}/{c}?fields=status_code', had=120)
    else:
        if not url_gambar: raise RuntimeError('Instagram perlukan poster (tiada imej)')
        c = panggil(f'{FB}/{IG_ID}/media', {'image_url': url_gambar, 'caption': t.get('kapsyen', '')})['id']
        tunggu_siap(f'{FB}/{c}?fields=status_code')
    m = panggil(f'{FB}/{IG_ID}/media_publish', {'creation_id': c})['id']
    komen = komen_pertama('instagram', m, t.get('komen_pertama'))
    link = panggil(f'{FB}/{m}?fields=permalink').get('permalink')
    return {'ok': True, 'id': m, 'url': link, **({'komen': komen} if komen else {})}


def post_threads(t, url_gambar, mula_dari=0, sebelum=None, video_url=None):
    posts = [p for p in (t.get('thread') or []) if p.strip()] or [t.get('kapsyen', '')[:500]]
    pertama = sebelum
    for i, teks in enumerate(posts):
        if i < mula_dari: continue
        if sebelum: time.sleep(5)  # beri masa post sebelumnya wujud sebelum dibalas
        d = {'text': teks}
        if i == 0 and not video_url: d['topic_tag'] = t.get('topik_threads') or 'Terengganu'  # Ketua: topik Threads sentiasa Terengganu (video + topic_tag ditolak API semasa publish)
        if i == 0 and video_url: d.update(media_type='VIDEO', video_url=video_url)
        elif i == 0 and url_gambar: d.update(media_type='IMAGE', image_url=url_gambar)
        else: d['media_type'] = 'TEXT'
        if sebelum: d['reply_to_id'] = sebelum
        try: c = panggil(f'{TH}/me/threads', d)['id']
        except RuntimeError as e:
            if 'topic_tag' not in d: raise
            print('amaran: topic_tag ditolak API, cuba tanpa topik:', str(e)[:160], file=sys.stderr)
            d.pop('topic_tag'); c = panggil(f'{TH}/me/threads', d)['id']
        tunggu_siap(f'{TH}/{c}?fields=status', had=120 if (i == 0 and video_url) else 30)
        sebelum = panggil(f'{TH}/me/threads_publish', {'creation_id': c})['id']
        pertama = pertama or sebelum
    link = panggil(f'{TH}/{pertama}?fields=permalink').get('permalink')
    return {'ok': True, 'id': pertama, 'url': link}


def ulang_komen(t, dry_run=False):
    """Ulang komen pertama untuk post yang sudah terbit. Langkau platform yang komen_status.ok atau komen sudah wujud."""
    if t.get('status') not in ('terbit', 'lulus'): sys.exit(f'Ditolak: status "{t.get("status")}" (perlu terbit/lulus).')
    teks, pautan, lama = t.get('komen_pertama'), t.get('pautan') or {}, t.get('komen_status') or {}
    if not (teks or '').strip(): sys.exit('Tiada komen_pertama.')
    hasil = {}
    for plat in ('facebook', 'instagram'):
        if plat not in pautan or (lama.get(plat) or {}).get('ok'): continue
        try:
            if plat == 'facebook':
                oid = pautan[plat].rstrip('/').split('/')[-1]
            else:
                kod = pautan[plat].rstrip('/').split('/')[-1]
                lst = panggil(f'{FB}/{IG_ID}/media?fields=id,permalink&limit=100').get('data') or []
                oid = next((m['id'] for m in lst if kod in m.get('permalink', '')), None)
                if not oid: raise RalatMeta(json.dumps({'error': {'message': 'media IG tidak dijumpai dalam 100 terkini'}}))
            hasil[plat] = {'komen': ({'dry_run': True, 'objek': oid, 'sudah_ada': komen_sedia_ada(plat, oid, teks)[0] is not None, 'boleh_baca_komen': komen_sedia_ada(plat, oid, teks)[1]} if dry_run
                                    else komen_pertama(plat, oid, teks, tunggu=(0, 12, 30)))}
        except RuntimeError as e:
            hasil[plat] = {'komen': {'ok': False, 'cubaan': 0, 'jenis': jenis_ralat(e), 'ralat': str(e)[:300]}}
    print(json.dumps(hasil, ensure_ascii=False))


def main():
    a = argparse.ArgumentParser(); a.add_argument('tugasan'); a.add_argument('--poster'); a.add_argument('--video-url', help='URL awam MP4 (alat/hos-video.py) untuk post format video'); a.add_argument('--dry-run', action='store_true'); a.add_argument('--paksa', action='store_true'); a.add_argument('--komen-sahaja', action='store_true', help='ulang komen pertama sahaja untuk post yang sudah terbit (tiada post semula)')
    o = a.parse_args()
    t = json.load(open(o.tugasan)); t = t.get('data', t)
    if o.komen_sahaja: return ulang_komen(t, o.dry_run)
    if t.get('status') != 'lulus': sys.exit(f'Ditolak: status tugasan "{t.get("status")}", bukan "lulus". Hanya post yang Ketua luluskan boleh diterbitkan.')
    kunci = t.get('terbit_kunci') or {}
    if kunci.get('masa') and not o.paksa and not o.dry_run:  # kunci penerbitan (Hafsah): elak dua sesi post serentak
        import datetime as _dt
        try:
            umur = (_dt.datetime.now(_dt.timezone.utc) - _dt.datetime.fromisoformat(kunci['masa'].replace('Z', '+00:00'))).total_seconds()
        except ValueError:
            umur = 0
        if umur < 1800 and kunci.get('sesi') != os.environ.get('ORKESTRA_SESI'):
            sys.exit(f'Ditolak: terbit_kunci aktif ({kunci.get("oleh")}, {int(umur)} s lalu). Tunggu atau guna --paksa.')
    plat = t.get('platform') or []
    sudah = {**(t.get('pautan_lama') or {}), **(t.get('pautan') or {})}
    langkau = [p for p in plat if p in sudah and not o.paksa]
    if langkau:  # elak post berganda: platform ini sudah pernah diterbitkan (post ditarik balik lalu diluluskan semula)
        print(f'amaran: langkau {langkau}, sudah ada pautan; guna --paksa untuk post semula', file=sys.stderr)
        plat = [p for p in plat if p not in langkau]
    poster = o.poster
    if not poster and t.get('id'): poster = f"kandungan/poster/{t['id']}/poster.png"
    jpeg = None if o.video_url else ke_jpeg(poster) if poster and os.path.exists(poster) and any(p in plat for p in ('facebook', 'instagram', 'threads')) else None
    if o.dry_run:
        print(json.dumps({'dry_run': True, 'platform': plat, 'poster_jpeg_bytes': len(jpeg) if jpeg else 0,
                          'kapsyen_aksara': len(t.get('kapsyen', '')), 'thread_post': len(t.get('thread') or [])}, ensure_ascii=False)); return
    hasil, url_gambar = {}, None
    if o.video_url:  # video penerangan Ketua: FB video, IG Reels, Threads video
        if 'facebook' in plat:
            try: hasil['facebook'] = post_facebook_video(t, o.video_url)
            except Exception as e: hasil['facebook'] = {'ok': False, 'ralat': str(e)}
        if 'instagram' in plat:
            try: hasil['instagram'] = post_instagram(t, None, o.video_url)
            except Exception as e: hasil['instagram'] = {'ok': False, 'ralat': str(e)}
        if 'threads' in plat:
            try: hasil['threads'] = post_threads(t, None, video_url=o.video_url)
            except Exception as e: hasil['threads'] = {'ok': False, 'ralat': str(e)}
        for p in ('x', 'tiktok'):
            if p in plat: hasil[p] = {'ok': False, 'manual': True, 'ralat': 'X: post manual' if p == 'x' else 'TikTok: guna alat/tiktok-antrian.py --video-url (draf ke inbox)'}
        print(json.dumps(hasil, ensure_ascii=False)); return
    if 'facebook' in plat or (jpeg and any(p in plat for p in ('instagram', 'threads'))):
        try:
            fb, url_gambar = post_facebook(t, jpeg) if 'facebook' in plat else (None, None)
            if fb: hasil['facebook'] = fb
            if url_gambar is None and jpeg and 'facebook' not in plat:
                # hos imej tanpa terbit: muat naik foto FB tidak diterbitkan, guna URL CDN
                r = panggil(f'{FB}/{PAGE_ID}/photos', {'published': 'false'}, {'source': ('poster.jpg', jpeg, 'image/jpeg')})
                imgs = panggil(f"{FB}/{r['id']}?fields=images").get('images') or []
                url_gambar = max(imgs, key=lambda i: i.get('width', 0))['source'] if imgs else None
        except Exception as e: hasil['facebook'] = {'ok': False, 'ralat': str(e)}
    if 'instagram' in plat:
        try: hasil['instagram'] = post_instagram(t, url_gambar)
        except Exception as e: hasil['instagram'] = {'ok': False, 'ralat': str(e)}
    if 'threads' in plat:
        try: hasil['threads'] = post_threads(t, url_gambar)
        except Exception as e: hasil['threads'] = {'ok': False, 'ralat': str(e)}
    for p in ('x', 'tiktok'):
        if p in plat: hasil[p] = {'ok': False, 'manual': True, 'ralat': 'X: post manual' if p == 'x' else 'TikTok: guna alat/tiktok-antrian.py (draf ke inbox)'}
    print(json.dumps(hasil, ensure_ascii=False))


if __name__ == '__main__':
    main()
