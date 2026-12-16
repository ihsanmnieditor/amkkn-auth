"""Karusel untuk penjadual AMK KN: Facebook multi-foto, Instagram CAROUSEL, Threads CAROUSEL.

Dipanggil oleh jadual_post.py apabila tugasan ada lebih daripada satu poster. Satu poster tetap guna fungsi
asal meta_post (M.post_facebook / M.post_instagram / M.post_threads).

Bergantung pada modul meta_post (M) yang mesti menyediakan: M.panggil(url, data=None, files=None),
M.FB, M.TH, M.PAGE_ID, M.IG_ID. Jika salah satu tiada, ralat yang jelas dilempar (tidak diam-diam gagal).
"""
import json, time

HAD = 10  # had imej setiap karusel (IG & FB)


def _sedia(M):
    for nama in ('panggil', 'FB', 'TH', 'PAGE_ID', 'IG_ID'):
        if not hasattr(M, nama):
            raise RuntimeError(f'meta_post tiada "{nama}": karusel tidak disokong oleh versi ini')


def _tunggu(M, url, had=30):
    time.sleep(2)  # bekas baru dicipta kadang-kadang belum dikenali
    for _ in range(had):
        s = M.panggil(url)
        if s.get('status_code') in ('FINISHED', None) or s.get('status') == 'FINISHED': return
        if s.get('status_code') == 'ERROR' or s.get('status') == 'ERROR': raise RuntimeError(f'bekas media gagal: {s}')
        time.sleep(3)
    raise RuntimeError('bekas media belum siap selepas had tunggu')


def facebook(M, t, jpegs):
    """Pulang (hasil, None). Satu imej = foto biasa; lebih = satu post multi-foto."""
    _sedia(M)
    if len(jpegs) == 1:
        return M.post_facebook(t, jpegs[0])
    kap = t.get('kapsyen_fb') or t.get('kapsyen') or '\n\n'.join(t.get('thread') or [])
    ids = [M.panggil(f'{M.FB}/{M.PAGE_ID}/photos', {'published': 'false'}, {'source': ('poster.jpg', j, 'image/jpeg')})['id'] for j in jpegs[:HAD]]
    data = {'message': kap}
    for i, mid in enumerate(ids): data[f'attached_media[{i}]'] = json.dumps({'media_fbid': mid})
    pid = M.panggil(f'{M.FB}/{M.PAGE_ID}/feed', data)['id']
    hasil = {'ok': True, 'id': pid, 'url': f'https://www.facebook.com/{pid}'}
    if hasattr(M, 'komen_pertama'):
        k = M.komen_pertama('facebook', pid, t.get('komen_pertama'))
        if k: hasil['komen'] = k
    return hasil, None


def instagram(M, t, urls):
    """Karusel IG: setiap imej jadi bekas anak, kemudian bekas CAROUSEL. urls = URL awam setiap slaid."""
    _sedia(M)
    anak = []
    for u in urls[:HAD]:
        a = M.panggil(f'{M.FB}/{M.IG_ID}/media', {'image_url': u, 'is_carousel_item': 'true'})['id']
        _tunggu(M, f'{M.FB}/{a}?fields=status_code'); anak.append(a)
    c = M.panggil(f'{M.FB}/{M.IG_ID}/media', {'media_type': 'CAROUSEL', 'children': ','.join(anak), 'caption': t.get('kapsyen', '')})['id']
    _tunggu(M, f'{M.FB}/{c}?fields=status_code')
    m = M.panggil(f'{M.FB}/{M.IG_ID}/media_publish', {'creation_id': c})['id']
    hasil = {'ok': True, 'id': m, 'url': M.panggil(f'{M.FB}/{m}?fields=permalink').get('permalink')}
    if hasattr(M, 'komen_pertama'):
        k = M.komen_pertama('instagram', m, t.get('komen_pertama'))
        if k: hasil['komen'] = k
    return hasil


def threads(M, t, urls):
    """Siaran pertama Threads = karusel (teks + topik Terengganu); baki teks thread dibalas berantai."""
    _sedia(M)
    posts = [p for p in (t.get('thread') or []) if p.strip()] or [t.get('kapsyen', '')[:500]]
    anak = []
    for u in urls[:HAD]:
        a = M.panggil(f'{M.TH}/me/threads', {'media_type': 'IMAGE', 'image_url': u, 'is_carousel_item': 'true'})['id']
        _tunggu(M, f'{M.TH}/{a}?fields=status'); anak.append(a)
    c = M.panggil(f'{M.TH}/me/threads', {'text': posts[0], 'media_type': 'CAROUSEL', 'children': ','.join(anak),
                                         'topic_tag': t.get('topik_threads') or 'Terengganu'})['id']
    _tunggu(M, f'{M.TH}/{c}?fields=status', had=120)
    pertama = sebelum = M.panggil(f'{M.TH}/me/threads_publish', {'creation_id': c})['id']
    for teks in posts[1:]:
        time.sleep(5)
        c = M.panggil(f'{M.TH}/me/threads', {'text': teks, 'media_type': 'TEXT', 'reply_to_id': sebelum})['id']
        _tunggu(M, f'{M.TH}/{c}?fields=status')
        sebelum = M.panggil(f'{M.TH}/me/threads_publish', {'creation_id': c})['id']
    return {'ok': True, 'id': pertama, 'url': M.panggil(f'{M.TH}/{pertama}?fields=permalink').get('permalink')}
