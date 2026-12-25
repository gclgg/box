# -*- coding: utf-8 -*-
# by @嗷呜
"""闪爪影视 / 山楂影视（原趣看影视 qkys.qukanwh.com 已停用）。

2026-12 服务端迁移至新地址并废弃 RSA 加密，全部改为明文 JSON。
init 会优先从官方 domainPath.json 读取当前域名，失败则回退内置 IP。
"""
import base64
import json
import random
import sys

sys.path.append('..')
from base.spider import Spider


class Spider(Spider):

    def init(self, extend=""):
        self.extend = extend or ""
        self.headers = {
            'User-Agent': 'okhttp/4.12.0',
            'client': 'app',
            'deviceType': 'Android',
            'Content-Type': 'application/json;charset=UTF-8',
            'deviceId': self.getdid(),
            'token': ''
        }
        self.host = self._resolve_host(self.extend)
        self._init_visitor()

    def getName(self):
        return '山楂影视'

    def isVideoFormat(self, url):
        import re
        return bool(re.search(r'\.(m3u8|mp4|flv|ts)(?:\?|$)', str(url or ''), re.I))

    def manualVideoCheck(self):
        return False

    def destroy(self):
        pass

    # 官方动态域名配置；失败时回退到当前可用 IP
    domain_url = 'http://osstexll.oss-rg-china-mainland.aliyuncs.com/domainPath.json'
    fallback_host = 'http://82.156.118.137:88'

    def _resolve_host(self, extend):
        candidates = []
        if extend:
            candidates.append(str(extend).strip())
        try:
            data = self.fetch(self.domain_url, headers=self.headers, timeout=10).json()
            urls = data.get('url') if isinstance(data, dict) else None
            if isinstance(urls, list):
                candidates.extend(urls)
        except Exception as e:
            print(f"[spider] 域名配置获取失败，使用内置地址: {e}")
        for c in candidates:
            host = str(c or '').strip().rstrip('/')
            if host.startswith(('http://', 'https://')):
                return host
        return self.fallback_host

    def _init_visitor(self):
        try:
            res = self.fetch(f"{self.host}/api/v1/app/user/visitorInfo",
                             headers=self.headers, timeout=10).json() or {}
            data = res.get('data') or {}
            self.headers['token'] = data.get('token') or ''
            if data.get('deviceid'):
                self.headers['deviceId'] = str(data['deviceid'])
        except Exception as e:
            print(f"[spider] visitorInfo 失败: {e}")

    def _post(self, path, payload=None):
        return self.post(f"{self.host}{path}", headers=self.headers,
                         json=payload if payload is not None else {}, timeout=12).json() or {}

    def _get(self, path, params=None):
        return self.fetch(f"{self.host}{path}", headers=self.headers,
                          params=params, timeout=12).json() or {}

    def homeContent(self, filter):
        res = self._post('/api/v1/app/screen/screenType')
        cate = {'类型': 'type', '地区': 'area', '年份': 'year'}
        sort = {
            'key': 'sort',
            'name': '排序',
            'value': [{'n': '最新', 'v': 'NEWEST'}, {'n': '热门', 'v': 'HOT'}, {'n': '收藏', 'v': 'COLLECT'}]
        }
        classes, filters = [], {}
        for k in res.get('data') or []:
            if not k.get('id'):
                continue
            tid = str(k['id'])
            classes.append({'type_name': k.get('name', ''), 'type_id': tid})
            items = []
            for v in k.get('children') or []:
                if v.get('name') in cate:
                    items.append({
                        'name': v['name'],
                        'key': cate[v['name']],
                        'value': [{'n': i['name'], 'v': i['name']} for i in v.get('children') or []]
                    })
            items.append(sort)
            filters[tid] = items
        print(f"[spider] homeContent host={self.host} 分类数={len(classes)}")
        return {'class': classes, 'filters': filters}

    def homeVideoContent(self):
        groups = self._post('/api/v1/app/recommend/recommendList').get('data') or []
        videos, seen = [], set()
        for g in groups:
            if g.get('id') is None:
                continue
            res = self._post('/api/v1/app/recommend/recommendSubList',
                             {'condition': g['id'], 'pageNum': 1, 'pageSize': 40})
            for item in (res.get('data') or {}).get('records') or []:
                v = self.getlist([item])[0]
                if v['vod_id'] not in seen:
                    seen.add(v['vod_id'])
                    videos.append(v)
        return {'list': videos}

    def categoryContent(self, tid, pg, filter, extend):
        condition = {
            'classify': '', 'region': '', 'sreecnTypeEnum': 'NEWEST',
            'typeId': str(tid), 'year': '', 'area': '', 'type': ''
        }
        for k, v in (extend or {}).items():
            if not v:
                continue
            if k == 'sort':
                condition['sreecnTypeEnum'] = v
            elif k in ('area', 'region'):
                condition['region'] = v
            elif k in ('type', 'classify'):
                condition['classify'] = v
            elif k == 'year':
                condition['year'] = v
        jdata = {'condition': condition, 'pageNum': int(pg), 'pageSize': 40}
        try:
            res = self._post('/api/v1/app/screen/screenMovie', jdata)
            data = res.get('data') or {}
            records = data.get('records') or []
            return {
                'list': self.getlist(records),
                'page': int(pg),
                'pagecount': max(int(data.get('pages') or 1), int(pg)),
                'limit': 40,
                'total': int(data.get('total') or len(records))
            }
        except Exception as e:
            print(f"[spider] categoryContent 错误: {e}")
            return {'list': [], 'page': int(pg)}

    def detailContent(self, ids):
        raw_id = str(ids[0]) if ids else ''
        parts = raw_id.split('@@')
        vid = parts[0]
        type_id = parts[-1] if len(parts) > 1 else ''
        if not vid:
            return {'list': []}

        desc = self._post('/api/v1/app/play/movieDesc', {'id': vid, 'typeId': type_id}).get('data') or {}
        play_params = {'id': vid, 'source': 0, 'typeId': type_id}
        first = self._post('/api/v1/app/play/movieDetails', play_params).get('data') or {}
        players = first.get('moviePlayerList') or []

        vod = {
            'vod_id': raw_id,
            'vod_name': desc.get('name') or first.get('name', ''),
            'vod_pic': desc.get('cover') or first.get('cover', ''),
            'vod_year': desc.get('year', ''),
            'vod_area': desc.get('area', ''),
            'vod_actor': desc.get('star', ''),
            'vod_director': desc.get('director', ''),
            'vod_content': desc.get('introduce', ''),
            'vod_play_from': '',
            'vod_play_url': ''
        }

        play_from, play_url = [], []
        for player in players:
            pid = player.get('id')
            if pid is None:
                continue
            pdata = first if pid == first.get('playerId') else \
                self._post('/api/v1/app/play/movieDetails', {**play_params, 'playerId': pid}).get('data') or {}
            episodes = pdata.get('episodeList') or []
            if not episodes:
                continue
            names = []
            for ep in episodes:
                eid = ep.get('id')
                if eid is None:
                    continue
                payload = {**play_params, 'playerId': pid, 'episodeId': eid}
                names.append(f"{ep.get('episode') or '正片'}${self.e64(json.dumps(payload))}")
            if names:
                play_from.append(str(player.get('moviePlayerName') or f'线路{pid}'))
                play_url.append('#'.join(names))
        vod['vod_play_from'] = '$$$'.join(play_from)
        vod['vod_play_url'] = '$$$'.join(play_url)
        return {'list': [vod]}

    def searchContent(self, key, quick, pg="1"):
        jdata = {'condition': {'value': str(key)}, 'pageNum': int(pg), 'pageSize': 40}
        try:
            res = self._post('/api/v1/app/search/searchMovie', jdata)
            data = res.get('data') or {}
            return {'list': self.getlist(data.get('records') or []), 'page': int(pg),
                    'pagecount': int(data.get('pages') or 1), 'limit': 40,
                    'total': int(data.get('total') or 0)}
        except Exception as e:
            print(f"[spider] searchContent 错误: {e}")
            return {'list': [], 'page': int(pg)}

    def playerContent(self, flag, id, vipFlags):
        try:
            payload = json.loads(self.d64(id))
        except Exception:
            return {'parse': 0, 'url': ''}
        if not isinstance(payload, dict):
            return {'parse': 0, 'url': ''}
        data = self._post('/api/v1/app/play/movieDetails', payload).get('data') or {}
        player_url = data.get('url') or ''
        if not player_url:
            return {'parse': 0, 'url': ''}
        # 优先用源站原始 m3u8：分片完整且从 0 秒开始；
        # analysisMovieUrl 的缓存中转地址会丢分片，部分播放器因此起点异常。
        url = player_url
        if not self.isVideoFormat(player_url):
            try:
                ana = self._get('/api/v1/app/play/analysisMovieUrl',
                                {'playerUrl': player_url, 'playerId': payload.get('playerId', '')})
                url = ana.get('data') or player_url
            except Exception as e:
                print(f"[spider] analysisMovieUrl 错误: {e}")
        return {'parse': 0, 'url': url, 'header': {'User-Agent': 'okhttp/4.12.0'}}

    def localProxy(self, param):
        pass

    def liveContent(self, url):
        pass

    def getdid(self):
        did = self.getCache('ldid')
        if not did:
            did = ''.join(random.choice('0123456789abcdef') for _ in range(16))
            self.setCache('ldid', did)
        return did

    def getlist(self, data):
        videos = []
        for i in data:
            if not isinstance(i, dict) or not i.get('id'):
                continue
            videos.append({
                'vod_id': f"{i['id']}@@{i.get('typeId', '')}",
                'vod_name': i.get('name', ''),
                'vod_pic': i.get('cover', ''),
                'vod_year': i.get('year', ''),
                'vod_remarks': self._remarks(i)
            })
        return videos

    def _remarks(self, item):
        """海报角标：电影(M16)不显示集数；剧集类显示「更新至X集」。"""
        if str(item.get('typeId') or '') == 'M16':
            return ''
        ep = item.get('totalEpisode')
        if ep is None or ep == '':
            return ''
        try:
            n = int(ep)
        except (ValueError, TypeError):
            return ''
        return f'更新至{n}集' if n > 0 else ''

    def e64(self, text):
        try:
            return base64.urlsafe_b64encode(text.encode('utf-8')).decode('ascii').rstrip('=')
        except Exception:
            return ""

    def d64(self, encoded_text):
        try:
            s = str(encoded_text)
            s += '=' * ((4 - len(s) % 4) % 4)
            return base64.urlsafe_b64decode(s.encode('ascii')).decode('utf-8')
        except Exception:
            return ""
