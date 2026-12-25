# -*- coding: utf-8 -*-
# by @嗷呜
import json
import random
import sys
from base64 import b64encode, b64decode
from concurrent.futures import ThreadPoolExecutor

# 引入 RSA 加解密所需模块
from Crypto.PublicKey import RSA
from Crypto.Cipher import PKCS1_v1_5

sys.path.append('..')
from base.spider import Spider


class Spider(Spider):

    def init(self, extend=""):
        self._init_rsa_keys()
        did = self.getdid()
        self.headers.update({'deviceId': did})
        token = self.gettk()
        self.headers.update({'token': token})

    def getName(self):
        return '快看影视'

    def isVideoFormat(self, url):
        pass

    def manualVideoCheck(self):
        pass

    def destroy(self):
        pass

    # 1. 修改为主机地址
    host = 'http://qkys.qukanwh.com'

    # 2. 同步原脚本的配置请求头
    headers = {
        'HOST': 'qkys.qukanwh.com',
        'User-Agent': 'okhttp/4.12.0',
        'client': 'app',
        'deviceType': 'Android',
        'Referer': ''
    }

    # 3. 导入原脚本中的 RSA 密钥对与配置
    # 注意：原公钥(1024位)与原私钥(2048位)不是同一对，见下方 _init_rsa_keys 说明
    publicKey_str = "-----BEGIN PUBLIC KEY-----\nMIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQCoYt0BP77U+DM08BiI/QbSRIfxijXo85BTPqIM1Ow8BNwhLETzRIZ+dEwdWDbydG/PspgBAfRpGaYVdJYtvaC2JnoO8+Ik6qMWojfEJxSFLa0Pb0A892tun4gsxoEMjcreZ+YGyaBxAfqX0BSMfdrOgIYaZQjYrw9TRLlUT31QoQIDAQAB\n-----END PUBLIC KEY-----"
    privateKey_str = "-----BEGIN PRIVATE KEY-----\nMIIEvAIBADANBgkqhkiG9w0BAQEFAASCBKYwggSiAgEAAoIBAQCquQQ5r6+yJI8CDFkXRp8vUsdD45ov8EP12ooLs56ca2DQXaSNGS9910bAPVA9chkp0mKIvKqjAsHz5Tl9EeNPblarGEeJUIxpxZtiSqNTpvtiD/TjhpzuHYic7RAfQ/h7p/ypE8ymU42pYjsB5t26Mv6XgkLV+jzrSf73HlCuS0iMyLmt6zz3Mw9izM13EpB8iFLtfbbYymycKTx4RAmPQLwhNGex/AlUIYxXP4R2yyaa4W6mEtc6aME2QuzJFxPgP3HJ9NBx/LWVn4skxWjZ7zg+VRQRHnjyVaSLu3Z5gN5ITWCyE32qaHJa6WBahZj5jWhRyAG1bQ+xKJa8lBL5AgMBAAECggEAUwv9SjJ0PSwbhNuM2w23kcWquROWhYtTA91zGY4esehqB/IFgb2mpIh8Gje5OKqwIu/8jpd4SiOlRYdUF8sD0DfUYRZGdj2AkFNX6tBz8tVfo6wvbB6naA1lzzBij1L5JO3qsjS3cJFkb+kg2yP66AC2Z+0tpfk8eRhdtshAZwfcd1DEGt1uAvYL1eaUK9HRvpt9lPeGcHERDl2hBd4uyaF0K1O+zF9y59nYbTySWPxRZq3sFEE85xRMlstD7YZi7W2gKvMFRD4/FKmrZ3m7aKJRITtyKOyyPcYmepNv3Qv7kk59Pg38n2WWQ0Ra/bCH3E48YNCnQvZMpitkTfJhoQKBgQDbnROOYTP8OTJ6f/qhoGjxeO3x1VOaOp8l0x7b0SCfoqNGS0Cyiqj72BmJtPMPqSTjn6MmNzqbg1KOdhXyzNozs+i5ccW1M56j96mr5I/Z0FpE3oyIHNfDDBlf9M8YQqEF9oYxniYYft9oapO7cRQkHER6qpvnHTavwlv4m78CXwKBgQDHAjs2YlpKDdI1lcbZJCc7TwtH+Pd2bUki8YXafWNcPhITQHbOZjr310eK1QJC6GJncjkOqbX7yv3ivvTO35FZTQhuA1xEG1P00FG8bE0tHYPIwQHi9y0eA5cieMdo8E6XYria1mw/3fqSQEsfZyJlR32JQIoGAipM8iO1X2nZpwKBgDkMFIhnt5lNQk+P7wsNIDWZtDWdtJnboHuy29E+Abt2A/O+mI/IdRz2hau/1WO8DFkUnszOi+rZshhPlGP90rCbi1igtTrcrdjp/KkqNjPea5R4OwkgdOu1uOG0NheXNzzVTQaWjk7Opjn5dWa7eP/oV+GFb/oZHJuLYVizHGsBAoGADA7rjZEKDYCm4w5PPSr+oY5ZjaPdQrS+gLqHtMRyN82fBMGcMUdqfUfzEstzVqCEDeaS5HuOBlK3bXzKkppjUTjksN3NQmcxgBz7RuJ9DqXCLXDcb2cwuafYCYOt+YLOEEgwDVm+t2P44dG5e46hO+fICH/7nP+WlpD5buz4GfMCgYB57r3g/6hi9WUDnfc7ZAzWMqR0EhJVYKYy+KFEtdIPzhkkIHq5RASe88E9kzoGoZFdb3tIjvGZWcHerirrqWkMsuQtP/Qi0zjieid5tAPj+r4kbiCVTw0E0jnmPBzGInQi7lpeTTKnG1fbyS5lBS+WmHfIuzpECgCkxhaT+LJJkg==\n-----END PRIVATE KEY-----"

    def _init_rsa_keys(self):
        """初始化并校验密钥对。

        原脚本的 publicKey_str 为 1024 位、privateKey_str 为 2048 位，
        两者模数不同，无法互相加解密，导致 movieDetails 始终解不出数据。
        这里从私钥推导出与之配对的公钥作为首选加密公钥，
        同时保留原 1024 位公钥作为备用，兼容服务端两种密钥配置。
        """
        self._dec_key = RSA.import_key(self.privateKey_str)
        self._paired_pub_key = RSA.import_key(self._dec_key.publickey().export_key())
        self._legacy_pub_key = RSA.import_key(self.publicKey_str)
        self._enc_keys = [self._paired_pub_key]
        if self._paired_pub_key.n != self._legacy_pub_key.n:
            self._enc_keys.append(self._legacy_pub_key)
            print("[spider] 警告：原公钥(1024位)与私钥(2048位)不匹配，已改用私钥配对的公钥；"
                  "若服务端实际使用1024位密钥，请把 privateKey_str 换成与之配对的私钥。")
        self._active_key = self._enc_keys[0]

    # RSA 公钥加密实现（自动按密钥长度分块，兼容长明文）
    def rsa_encrypt(self, text, key=None):
        try:
            key = key or self._active_key
            cipher = PKCS1_v1_5.new(key)
            data = text.encode('utf-8') if isinstance(text, str) else text
            chunk_size = key.size_in_bytes() - 11
            cipher_text = b""
            for offset in range(0, len(data), chunk_size):
                cipher_text += cipher.encrypt(data[offset:offset + chunk_size])
            return b64encode(cipher_text).decode('utf-8')
        except Exception as e:
            print(f"RSA加密失败: {e}")
            return ""

    # RSA 私钥解密实现（按密钥长度动态分块，密文长度异常时明确返回空）
    def rsa_decrypt(self, text, key=None):
        try:
            if not text:
                return ""
            key = key or self._dec_key
            cipher = PKCS1_v1_5.new(key)
            raw_bytes = b64decode(text.encode('utf-8'))
            block_size = key.size_in_bytes()
            decrypted = b""
            for offset in range(0, len(raw_bytes), block_size):
                chunk = raw_bytes[offset:offset + block_size]
                if len(chunk) != block_size:
                    # 密文块长度与私钥不匹配（例如 1024 位密文用 2048 位私钥解）
                    return ""
                plain = cipher.decrypt(chunk, None)
                if plain is None:
                    return ""
                decrypted += plain
            return decrypted.decode('utf-8')
        except Exception as e:
            print(f"RSA解密失败: {e}")
            return ""

    # 统一封装：RSA 加密请求 + 解密响应，必要时自动尝试备用公钥
    def _post_rsa(self, params):
        plain = json.dumps(params)
        for key in self._enc_keys:
            enc = self.rsa_encrypt(plain, key)
            if not enc:
                continue
            try:
                res = self.post(
                    f"{self.host}/api/v1/app/play/movieDetails",
                    headers=self.headers,
                    json={"key": enc}
                ).json() or {}
            except Exception as e:
                print(f"movieDetails 请求失败: {e}")
                continue
            decrypted = self.rsa_decrypt(res.get('data', ''))
            if decrypted:
                self._active_key = key
                try:
                    return json.loads(decrypted)
                except Exception as e:
                    print(f"movieDetails 响应解析失败: {e}")
                    return {}
        if len(self._enc_keys) > 1:
            print("[spider] 解密失败：若服务端使用1024位密钥，请把 privateKey_str 换成与 publicKey_str 配对的1024位私钥。")
        return {}

    def homeContent(self, filter):
        res = self.post(f"{self.host}/api/v1/app/screen/screenType", headers=self.headers).json() or {}
        result = {}
        cate = {
            "类型": "type",
            "地区": "area",
            "年份": "year"
        }
        sort = {
            'key': 'sort',
            'name': '排序',
            'value': [{'n': '最新', 'v': 'NEWEST'}, {'n': '热门', 'v': 'HOT'}, {'n': '收藏', 'v': 'COLLECT'}]
        }
        classes = []
        filters = {}
        for k in res.get('data') or []:
            if not k.get('id'):
                continue
            classes.append({
                'type_name': k['name'],
                'type_id': str(k['id'])
            })
            filters[str(k['id'])] = []
            for v in k.get('children') or []:
                if v.get('name') in cate:
                    filters[str(k['id'])].append({
                        'name': v['name'],
                        'key': cate[v['name']],
                        'value': [{'n': i['name'], 'v': i['name']} for i in v.get('children') or []]
                    })
            filters[str(k['id'])].append(sort)
        result['class'] = classes
        result['filters'] = filters
        return result

    def homeVideoContent(self):
        jdata = {
            "condition": {
                "sreecnTypeEnum": "NEWEST"
            },
            "pageNum": 1,
            "pageSize": 40
        }
        res = self.post(f"{self.host}/api/v1/app/screen/screenMovie", headers=self.headers, json=jdata).json() or {}
        return {'list': self.getlist((res.get('data') or {}).get('records') or [])}

    def categoryContent(self, tid, pg, filter, extend):
        # 保持最纯净的条件字段，移除任何空字符串占位，且不修改传入的 extend
        condition = {
            'sreecnTypeEnum': 'NEWEST',
            'typeId': int(tid) if str(tid).isdigit() else tid
        }
        if extend:
            ext = dict(extend)
            sort = ext.pop('sort', None)
            if sort:
                condition['sreecnTypeEnum'] = sort
            for k, v in ext.items():
                if v not in (None, ''):
                    condition[k] = v

        jdata = {
            'condition': condition,
            'pageNum': int(pg),
            'pageSize': 40,
        }
        try:
            res = self.post(f"{self.host}/api/v1/app/screen/screenMovie", headers=self.headers, json=jdata).json() or {}
            data = res.get('data') or {}
            records = data.get('records') if isinstance(data, dict) else None
            return {
                'list': self.getlist(records or []),
                'page': pg,
                'pagecount': 9999,
                'limit': 40,
                'total': 999999
            }
        except Exception as e:
            print(f"分类获取错误: {e}")
            return {'list': [], 'page': pg}

    def detailContent(self, ids):
        raw = ids[0].split('@@') if ids else []
        vid = raw[0] if raw else ''
        tid = raw[-1] if len(raw) > 1 else ''
        try:
            vid_int = int(vid)
        except (ValueError, TypeError):
            return {'list': []}

        try:
            res = self.post(f"{self.host}/api/v1/app/play/movieDesc",
                            headers=self.headers,
                            json={"id": vid_int, "typeId": tid}).json() or {}
            v = res.get('data') or {}
        except Exception as e:
            print(f"影片详情获取错误: {e}")
            v = {}

        vod = {
            'vod_id': ids[0],
            'type_name': v.get('typeName') or v.get('typeId', ''),
            'vod_year': v.get('year', ''),
            'vod_area': v.get('area', ''),
            'vod_actor': v.get('star', ''),
            'vod_director': v.get('director', ''),
            'vod_content': v.get('introduce', ''),
            'vod_play_from': '',
            'vod_play_url': ''
        }

        play_params = {
            "id": vid_int,
            "source": 0,
            "typeId": tid
        }
        decrypted_play_data = self._post_rsa(play_params)
        l = decrypted_play_data.get('moviePlayerList', [])
        if not l:
            return {'list': [vod]}

        n = {str(i['id']): i.get('moviePlayerName', '') for i in l}

        # 第一条线路
        m = dict(play_params)
        m.update({'playerId': l[0]['id']})
        first = self._post_rsa(m)
        pd = self.getv(m, first.get('episodeList', [])) if first else {}

        # 其余线路并发获取（限制最大并发数）
        if len(l) > 1:
            with ThreadPoolExecutor(max_workers=min(len(l) - 1, 8)) as executor:
                futures = {executor.submit(self.getd, play_params, player): player for player in l[1:]}
                for future, player in futures.items():
                    try:
                        o, p = future.result()
                        if p:
                            pd.update(self.getv(o, p))
                    except Exception as e:
                        print(f"多线程请求失败: {e}")

        w, e = [], []
        for i, x in pd.items():
            if x:
                w.append(n.get(i, '未知线路'))
                e.append(x)
        vod['vod_play_from'] = '$$$'.join(w)
        vod['vod_play_url'] = '$$$'.join(e)
        return {'list': [vod]}

    def searchContent(self, key, quick, pg="1"):
        jdata = {
            "condition": {
                "value": str(key)
            },
            "pageNum": int(pg),
            "pageSize": 40
        }
        try:
            res = self.post(f"{self.host}/api/v1/app/search/searchMovie", headers=self.headers, json=jdata).json() or {}
            return {'list': self.getlist((res.get('data') or {}).get('records') or []), 'page': pg}
        except Exception as e:
            print(f"搜索请求失败: {e}")
            return {'list': [], 'page': pg}

    def playerContent(self, flag, id, vipFlags):
        raw_id_str = self.d64(id)
        if not raw_id_str:
            return {'parse': 0, 'url': ''}
        try:
            jdata = json.loads(raw_id_str)
        except Exception:
            return {'parse': 0, 'url': ''}
        url_data = self._post_rsa(jdata)
        playerUrl = url_data.get('url', '')
        if not playerUrl:
            return {'parse': 0, 'url': ''}

        try:
            params = {'playerUrl': playerUrl, 'playerId': jdata.get('playerId', '')}
            pd = self.fetch(f"{self.host}/api/v1/app/play/analysisMovieUrl",
                            headers=self.headers, params=params).json() or {}
            url = pd.get('data', '') or ''
        except Exception as e:
            print(f"解析流媒体直链失败: {e}")
            url = ''
        return {'parse': 0, 'url': url,
                'header': {'User-Agent': 'okhttp/4.12.0'},
                'danmaku': 'http://127.0.0.1:9978/proxy?do=diydanmu'}

    def localProxy(self, param):
        pass

    def liveContent(self, url):
        pass

    def gettk(self):
        self.headers.update({'deviceId': self.getdid()})
        try:
            res = self.fetch(f"{self.host}/api/v1/app/user/visitorInfo", headers=self.headers).json() or {}
            return (res.get('data') or {}).get('token', '')
        except Exception:
            return ""

    def getdid(self):
        did = self.getCache('ldid')
        if not did:
            hex_chars = '0123456789abcdef'
            did = ''.join(random.choice(hex_chars) for _ in range(16))
            self.setCache('ldid', did)
        return did

    def getd(self, jdata, player):
        x = dict(jdata)
        x.update({'playerId': player['id']})
        decrypted = self._post_rsa(x)
        return x, decrypted.get('episodeList', []) if decrypted else []

    def getv(self, d, c):
        f = {str(d.get('playerId', '')): ''}
        g = []
        for i in c:
            j = dict(d)
            j.update({'episodeId': i['id']})
            g.append(f"{i['episode']}${self.e64(json.dumps(j))}")
        f[str(d.get('playerId', ''))] = '#'.join(g)
        return f

    def getlist(self, data):
        videos = []
        for i in data:
            if not i.get('id'):
                continue
            videos.append({
                'vod_id': f"{i['id']}@@{i.get('typeId', '')}",
                'vod_name': i.get('name', ''),
                'vod_pic': i.get('cover', ''),
                'vod_year': i.get('year', ''),
                'vod_remarks': i.get('totalEpisode', '')
            })
        return videos

    def e64(self, text):
        try:
            return b64encode(text.encode('utf-8')).decode('utf-8')
        except Exception:
            return ""

    def d64(self, encoded_text):
        try:
            s = encoded_text.replace('-', '+').replace('_', '/')
            s += '=' * (-len(s) % 4)
            return b64decode(s.encode('utf-8')).decode('utf-8')
        except Exception:
            return ""
