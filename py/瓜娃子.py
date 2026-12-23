# -*- coding: utf-8 -*-
"""
瓜子影视 —— TVBox / OK影视 Python 源（修复版 guazi.py）

本文件是在旧版 guazi.py 基础上，参照用户提供的「瓜子.py」（按嗷呜 Guazi 重写）
与「瓜子(1).py」（csp_Gz360，多线路 / 全清晰度 / 4K 校验）修复而成。

修复要点（与旧版的差异，均有两份参照版源码或实测依据）：
1. 鉴权：旧版 new_key 用 40 位随机 hex、固定先 signUp，服务端拒收；
   现按参照版改为
     new_key = SHA1(毫秒时间戳 + android_id) 的大写 hex（拿不到 android_id
     时退回 SHA1(uuid)），
     old_key = 18 字节设备串（秒级时间戳 + 随机 int + 0x03 0x00 +
     int4(java_hash(...)) + int4(java_hash(HMAC-SHA1 前 14 字节))），
     编码同时支持 hex 小写与 base64 两种写法（两份参照版各用一种）；
   流程改为 refresh → signIn → 仅当 signIn 返回 403 才 signUp，
   并在 401/403 时强制重登一次。
2. 请求头：旧版只有一套 3.0.6.4 渠道头；现内置 3.0.6.5 / 3.0.6.4 / 3.0.4.7
   三套渠道配置，被拒时自动轮换；ext 可用 code/Version/Ver/PackageName 覆盖。
3. 域名：由 5 个扩到 20 个（两份参照版的并集），按「上次可用优先」轮换，
   连续网络失败的域名短期跳过；DNS 被污染时可走五家 DoH 直连解析，手机
   开着 VPN 时可自动探测本机代理端口。
4. 依赖：旧版硬依赖 requests + pycryptodome，壳里缺包会直接 import 失败。
   现只用标准库（内置 AES-128-CBC 与 RSA PKCS#1 v1.5 实现，已与
   pycryptodome 逐项比对一致），任何 TVBox Python 壳都能加载。
5. 分类：补回「海外剧」等 11 个分类，并按参照版带上类型(sub)/地区/年份/排序
   四组筛选；导航优先读 App 的 getVodNav，失败才用内置表。
6. 详情：按线路分组，每集保留全部清晰度候选（play 的键既可能是线路名，
   也可能是 2160/1080 等清晰度，这里按数值判断分别处理）；选集 payload
   用 base64(JSON) 携带候选表，兼容旧版 "a=b&c=d" 原生串。
7. 播放：showOne 解析后先用 Lavf UA 探测直链，优先选「实测 4K」的候选，
   再按 1080/720/... 降级；整条线路失效时按剧集名/序号自动换线路；
   对做 UA 白名单过滤的 CDN，仍沿用旧版的本地 HLS 代理（壳支持时），
   代理不可用则安全退回直链 + header。
8. 兼容：无参实例化、init(ext)、getDependence、六接口 *args 兼容；
   ext 支持 {"sites": "...", "proxy": "...", "use_proxy": false,
   "code"/"Version"/"Ver"/"PackageName": "...", "msg": "..."}。

说明：沙箱出口 IP 被该 CDN 的边缘节点统一返回 403（连任意路径都是 403，
属机房 IP 拦截），因此本文件只完成了协议/解析/播放链路的离线与本地
模拟实测，真机壳内效果需以用户设备为准。
"""

import base64
import gzip
import hashlib
import hmac
import http.client
import json
import os
import random
import re
import socket
import ssl
import struct
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

try:
    from base.spider import Spider as _BaseSpider
except Exception:  # 壳外自测
    _BaseSpider = object

try:
    _HTTPServerClass = __import__("http.server", fromlist=["ThreadingHTTPServer"]).ThreadingHTTPServer
except Exception:  # pragma: no cover
    from http.server import HTTPServer as _HTTPServerClass
from http.server import BaseHTTPRequestHandler

try:
    from Crypto.Cipher import AES as _CAES  # 壳内若有 pycryptodome 就用它加速
    try:
        from Crypto.Cipher import PKCS1_v1_5 as _CPKCS  # noqa: F401
    except Exception:
        pass
except Exception:
    _CAES = None

# ============================== 常量 ==============================
# 两份参照版域名并集；「上次可用」的会排到最前
HOSTS = [
    "https://sdapi.wjwyms.com",
    "https://api.w32z7vtd.com",
    "https://apinew.qksov.com",
    "https://apinew.qwepe.com",
    "https://gzapi.45366fut.com",
    "https://gzapi.n55zw7th.com",
    "https://gzapi.tt9butrf.com",
    "https://gzapi.unggfd5u.com",
    "https://apinew.uozvr.com",
    "https://api.h27sq4f.com",
    "https://api.wbhxjjv.com",
    "https://sdapi.e2wu4ht.com",
    "https://sdapi.7wstgq6.com",
    "https://api.nstpsw.com",
    "https://api.anctjd.com",
    "https://sdapi.ug2wcj.com",
    "https://sdapi.r4u3kw.com",
    "https://api.rmedphk.com",
    "https://api.6a7nnf7.com",
    "https://api.umygrx3.com",
]

SIGN_SALT = "*&zvdvdvddbfikkkumtmdwqppp?|4Y!s!2br"
HMAC_KEY = b"d6fc3a4a06adbde89223bvefedc24fecde188aaa9161"
FALLBACK_ANDROID_ID = "1a2b3c4d5e6f7g8h"
RAND_CHARS = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"

RSA_PUBLIC_B64 = (
    "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQDUM5+/y8sPsWkd1/RQS64X259EUwxFXFE5HlA65MqrxnPs0JqoSRojSDy5QhwvROlaD6TwRQ"
    "HKMY2OAZ6SnQeUJsChTEFIR9qUkwrs3/MVUMxjsv6JS6Oe/juclyJGTgVmDhB55EafXsD0SQYVj/QXXsxR6ewR5E2kL52yAAD4yQIDAQAB"
)
RSA_PRIVATE_B64 = (
    "MIICdgIBADANBgkqhkiG9w0BAQEFAASCAmAwggJcAgEAAoGAe6hKrWLi1zQmjTT1ozbE4QdFeJGNxubxld6GrFGximxfMsMB6BpJhpcTouAqywAFppiKetUBBbXwYsYU"
    "1wNr648XVmPmCMCy4rY8vdliFnbMUj086DU6Z+/oXBdWU3/b1G0DN3E9wULRSwcKZT3wj/cCI1vsCm3gj2R5SqkA9Y0CAwEAAQKBgAJH+4CxV0/zBVcLiBCHvSANm0l7"
    "HetybTh/j2p0Y1sTXro4ALwAaCTUeqdBjWiLSo9lNwDHFyq8zX90+gNxa7c5EqcWV9FmlVXr8VhfBzcZo1nXeNdXFT7tQ2yah/odtdcx+vRMSGJd1t/5k5bDd9wAvYdI"
    "DblMAg+wiKKZ5KcdAkEA1cCakEN4NexkF5tHPRrR6XOY/XHfkqXxEhMqmNbB9U34saTJnLWIHC8IXys6Qmzz30TtzCjuOqKRRy+FMM4TdwJBAJQZFPjsGC+RqcG5UvVM"
    "iMPhnwe/bXEehShK86yJK/g/UiKrO87h3aEu5gcJqBygTq3BBBoH2md3pr/W+hUMWBsCQQChfhTIrdDinKi6lRxrdBnn0Ohjg2cwuqK5zzU9p/N+S9x7Ck8wUI53DKm8"
    "jUJE8WAG7WLj/oCOWEh+ic6NIwTdAkEAj0X8nhx6AXsgCYRql1klbqtVmL8+95KZK7PnLWG/IfjQUy3pPGoSaZ7fdquG8bq8oyf5+dzjE/oTXcByS+6XRQJAP/5ciy1b"
    "L3NhUhsaOVy55MHXnPjdcTX0FaLi+ybXZIfIQ2P4rb19mVq1feMbCXhz+L1rG8oat5lYKfpe8k83ZA=="
)
# 旧版固定 old_key（18 字节 base64），作为最后一档兼容尝试
LEGACY_OLD_KEY = "aLFBMWpxBrIDAD1Si/KVvm41"

# 三套渠道请求头；主用最新的 3.0.6.5，被拒时轮换
HEADER_PROFILES = [
    {"code": "GZ0055", "version": "2611020",
     "packagename": "com.l80f432b87.m257eee687.kdb80302e720261212",
     "ver": "3.0.6.5"},
    {"code": "GZ0313", "version": "2610029",
     "packagename": "com.x60cfee554.w83230d2f4.uec8ed91b320261202",
     "ver": "3.0.6.4"},
    {"code": "GZ0055", "version": "2604028",
     "packagename": "com.j72416e313.k5597a3177.r29942581220260512",
     "ver": "3.0.4.7"},
]
HDR_UA = "okhttp/3.12.0"
DEFAULT_PHONE_MODEL = "xiaomi-redmi note 8 pro"

PLAY_USER_AGENT = "Lavf/57.83.100"
PROXY_FETCH_UA = ("AppleCoreMedia/1.0.0.24A5390f (iPhone; U; CPU OS 27_0 "
                  "like Mac OS X; zh_cn)")
PLAY_REFERER = "http://WJiZxLXA2.com/"
DANMAKU_URL = "http://127.0.0.1:9978/proxy?do=diydanmu"

# 分类（顺序与 App 导航一致）；sub 为类型筛选（jar2 类目 id）
CATEGORIES = [("1", "电影"), ("2", "电视剧"), ("4", "动漫"), ("3", "综艺"),
              ("64", "短剧"), ("5", "海外剧"), ("74", "AI漫剧"), ("72", "音乐"),
              ("73", "电影解说"), ("70", "电竞解说"), ("71", "体育解说")]
SUBS = {
    "1": [("0", "全部"), ("5", "动作片"), ("29", "悬疑片"), ("6", "喜剧片"),
          ("7", "爱情片"), ("8", "科幻片"), ("9", "恐怖片"), ("10", "剧情片"),
          ("11", "战争片"), ("36", "动画片"), ("20", "纪录片"), ("38", "灾难片"),
          ("61", "犯罪片")],
    "2": [("0", "全部"), ("12", "国产剧"), ("13", "香港剧"), ("14", "台湾剧"),
          ("15", "欧美剧"), ("16", "日本剧"), ("17", "韩国剧"), ("18", "海外剧"),
          ("19", "泰国剧"), ("69", "新加坡剧")],
    "4": [("0", "全部"), ("30", "中国动漫"), ("31", "日本动漫"), ("32", "韩国动漫"),
          ("33", "欧美动漫")],
    "3": [("0", "全部"), ("22", "大陆综艺"), ("23", "港台综艺"), ("24", "日韩综艺"),
          ("25", "欧美综艺"), ("44", "海外综艺")],
}
AREAS = [("0", "全部"), ("大陆", "大陆"), ("香港", "香港"), ("台湾", "台湾"),
         ("欧美", "俄罗斯,加拿大,德国,意大利,法国,欧美,美国,英国,西班牙"),
         ("日本", "日本"), ("韩国", "韩国"), ("泰国", "泰国"),
         ("其他", "其他,印度,新加坡,马来西亚")]
SORTS = [("d_id", "综合"), ("d_addtime", "最新"), ("d_hits", "最热"),
         ("d_score", "高分")]

QUALITY_KEYS = ("3840", "2160", "1440", "1080", "720", "576", "480", "360", "240")
ADULT_RE = re.compile(
    r"(情色|色情|成人|伦理|倫理|理论|理論|三级|三級|无码|無碼|有码|有碼|步兵|"
    r"骑兵|騎兵|福利|自拍|探花|偷拍|露点|露點|激情|肉番|里番|裏番|岛国|島國|"
    r"島国|情欲|情慾|淫|同性)", re.I)
TOKEN_TTL_MS = 1800000  # 30 分钟
CACHE_TTL = 300
API_CONNECT_TIMEOUT = 8
API_READ_TIMEOUT = 18
CTRL_RE = re.compile(r"[\x00-\x1f\x7f]")
_CTX = ssl._create_unverified_context()  # App 的 OkHttp 是 trust-all

# 本机 VPN 代理端口（壳内 Python 不走系统 VPN，需要显式接管）
PROXY_PORTS = (10809, 10808, 7890, 7891, 7897, 8118, 9999, 2080, 20171,
               20170, 10810, 1080, 8888, 9090, 7892, 7893, 25373)
_PROXY_PICKED = [None]          # None=未扫到；"http://127.0.0.1:PORT"
_PROXY_DONE = [False]

# 原版 ext.msg 默认配置（解密 DJ.json 里 csp_Guazi 的 ext.msg 所得），
# 备注 / 线路前缀 / 简介前缀都取自这里；ext 传 msg 时以 msg 为准。
DEFAULT_JIDUO = {
    "vle": "提示完全免费", "wwn": "", "grm": "",
    "hnd": "", "zya": "1", "nkw": "在线",
    "ztl": "https://img-api.wuxie.de/acg/13/sp", "wca": "",
    "mgg": "I am ",
}
_EPISODE_TYPES = ("电视剧", "动漫", "综艺", "短剧", "AI漫剧")

# 海报图床 images.67c6c7a.com 的 DNS 在国内被污染（系统 DNS 给假 IP），
# 壳用 Glide 加载海报时走系统 DNS，拿不到真 IP 导致海报墙空白。
# 这里经 DNS 正常的图床代理回源；设为 "" 即关闭代理、改回原图直链。
# 备选同服务别名：https://wsrv.nl/?url=
IMG_PROXY = "https://images.weserv.nl/?url="

# ============================== 基础工具 ==============================
def _clean_str(s):
    if s is None:
        return ""
    return CTRL_RE.sub("", str(s)).strip()


def _java_hash(s):
    h = 0
    for ch in str(s):
        h = (31 * h + ord(ch)) & 0xFFFFFFFF
    if h >= 0x80000000:
        h -= 0x100000000
    return h


def _int4(v):
    v = v & 0xFFFFFFFF
    if v >= 0x80000000:
        v -= 0x100000000
    return struct.pack(">i", v)


def _rand16():
    return "".join(random.choice(RAND_CHARS) for _ in range(16))


def _md5_upper(s):
    return hashlib.md5(s.encode("utf-8")).hexdigest().upper()


def _hex_upper(b):
    return "".join("%02X" % x for x in b)


def _qnum(k):
    """清晰度键 -> 像素高度；无法识别返回 0。"""
    s = str(k).strip().lower()
    m = re.search(r"(\d{3,4})", s)
    if m:
        return int(m.group(1))
    if s in ("4k", "uhd", "2160p", "原画"):
        return 2160
    if s in ("8k", "4320p"):
        return 4320
    if s in ("2k", "1440p"):
        return 1440
    return 0


def _qlabel(n):
    if n >= 2160:
        return "4K"
    if n >= 1440:
        return "2K"
    if n >= 1080:
        return "1080P"
    if n >= 720:
        return "720P"
    if n >= 480:
        return "480P"
    if n > 0:
        return "%dP" % n
    return ""


def _sanitize(name):
    return str(name or "").replace("$", " ").replace("#", " ").replace("|", " ").strip()


# ============================== AES-128-CBC（纯标准库） ==============================
_SBOX = bytes.fromhex(
    "637c777bf26b6fc53001672bfed7ab76ca82c97dfa5947f0add4a2af9ca472c0"
    "b7fd9326363ff7cc34a5e5f171d8311504c723c31896059a071280e2eb27b275"
    "09832c1a1b6e5aa0523bd6b329e32f8453d100ed20fcb15b6acbbe394a4c58cf"
    "d0efaafb434d338545f9027f503c9fa851a3408f929d38f5bcb6da2110fff3d2"
    "cd0c13ec5f974417c4a77e3d645d197360814fdc222a908846eeb814de5e0bdb"
    "e0323a0a4906245cc2d3ac629195e479e7c8376d8dd54ea96c56f4ea657aae08"
    "ba78252e1ca6b4c6e8dd741f4bbd8b8a703eb5664803f60e613557b986c11d9e"
    "e1f8981169d98e949b1e87e9ce5528df8ca1890dbfe6426841992d0fb054bb16")
_INV_SBOX = bytearray(256)
for _i, _v in enumerate(_SBOX):
    _INV_SBOX[_v] = _i
_INV_SBOX = bytes(_INV_SBOX)
_RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1b, 0x36, 0x6c]


def _xtime(a):
    a <<= 1
    if a & 0x100:
        a = (a ^ 0x1b) & 0xff
    return a


def _mul(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        a = _xtime(a)
        b >>= 1
    return r


def _expand_key(key):
    nk = len(key) // 4
    nr = nk + 6
    w = [[key[4 * i], key[4 * i + 1], key[4 * i + 2], key[4 * i + 3]]
         for i in range(nk)]
    for i in range(nk, 4 * (nr + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = t[1:] + t[:1]
            t = [_SBOX[b] for b in t]
            t[0] ^= _RCON[i // nk - 1]
        elif nk > 6 and i % nk == 4:
            t = [_SBOX[b] for b in t]
        w.append([w[i - nk][j] ^ t[j] for j in range(4)])
    return w, nr


def _add_round_key(s, w, rnd):
    for c in range(4):
        k = w[rnd * 4 + c]
        for r in range(4):
            s[r][c] ^= k[r]


def _encrypt_block(block, w, nr):
    s = [[block[r + 4 * c] for c in range(4)] for r in range(4)]
    _add_round_key(s, w, 0)
    for rnd in range(1, nr + 1):
        for r in range(4):
            for c in range(4):
                s[r][c] = _SBOX[s[r][c]]
        for r in range(1, 4):
            s[r] = s[r][r:] + s[r][:r]
        if rnd != nr:
            for c in range(4):
                a0, a1, a2, a3 = s[0][c], s[1][c], s[2][c], s[3][c]
                s[0][c] = _mul(a0, 2) ^ _mul(a1, 3) ^ a2 ^ a3
                s[1][c] = a0 ^ _mul(a1, 2) ^ _mul(a2, 3) ^ a3
                s[2][c] = a0 ^ a1 ^ _mul(a2, 2) ^ _mul(a3, 3)
                s[3][c] = _mul(a0, 3) ^ a1 ^ a2 ^ _mul(a3, 2)
        _add_round_key(s, w, rnd)
    return bytes(s[r][c] for c in range(4) for r in range(4))


def _decrypt_block(block, w, nr):
    s = [[block[r + 4 * c] for c in range(4)] for r in range(4)]
    _add_round_key(s, w, nr)
    for rnd in range(nr - 1, -1, -1):
        for r in range(1, 4):
            s[r] = s[r][-r:] + s[r][:-r]
        for r in range(4):
            for c in range(4):
                s[r][c] = _INV_SBOX[s[r][c]]
        _add_round_key(s, w, rnd)
        if rnd != 0:
            for c in range(4):
                a0, a1, a2, a3 = s[0][c], s[1][c], s[2][c], s[3][c]
                s[0][c] = _mul(a0, 14) ^ _mul(a1, 11) ^ _mul(a2, 13) ^ _mul(a3, 9)
                s[1][c] = _mul(a0, 9) ^ _mul(a1, 14) ^ _mul(a2, 11) ^ _mul(a3, 13)
                s[2][c] = _mul(a0, 13) ^ _mul(a1, 9) ^ _mul(a2, 14) ^ _mul(a3, 11)
                s[3][c] = _mul(a0, 11) ^ _mul(a1, 13) ^ _mul(a2, 9) ^ _mul(a3, 14)
    return bytes(s[r][c] for c in range(4) for r in range(4))


def _pkcs7_pad(data):
    n = 16 - len(data) % 16
    return data + bytes([n]) * n


def _pkcs7_unpad(data):
    if not data:
        return data
    n = data[-1]
    if n < 1 or n > 16 or len(data) < n:
        return data
    return data[:-n]


def aes_encrypt(raw, key, iv):
    if _CAES is not None:  # 有 pycryptodome 时走 C 实现
        try:
            return _CAES.new(key, _CAES.MODE_CBC, iv).encrypt(_pkcs7_pad(raw))
        except Exception:
            pass
    w, nr = _expand_key(key)
    data = _pkcs7_pad(raw)
    out = b""
    prev = iv
    for i in range(0, len(data), 16):
        blk = bytes(x ^ y for x, y in zip(data[i:i + 16], prev))
        prev = _encrypt_block(blk, w, nr)
        out += prev
    return out


def aes_decrypt(raw, key, iv):
    if _CAES is not None:
        try:
            dec = _CAES.new(key, _CAES.MODE_CBC, iv).decrypt(raw)
            return _pkcs7_unpad(dec)
        except Exception:
            pass
    w, nr = _expand_key(key)
    out = b""
    prev = iv
    for i in range(0, len(raw) - len(raw) % 16, 16):
        blk = raw[i:i + 16]
        dec = _decrypt_block(blk, w, nr)
        out += bytes(x ^ y for x, y in zip(dec, prev))
        prev = blk
    return _pkcs7_unpad(out)


# ============================== RSA PKCS#1 v1.5（纯标准库） ==============================
def _der_read(b, i):
    tag = b[i]
    i += 1
    ln = b[i]
    i += 1
    if ln & 0x80:
        n = ln & 0x7f
        ln = int.from_bytes(b[i:i + n], "big")
        i += n
    return tag, b[i:i + ln], i + ln


def _parse_private(der):
    _, seq, _ = _der_read(der, 0)
    i = 0
    _, _ver, i = _der_read(seq, i)
    tag2, _v2, i2 = _der_read(seq, i)
    if tag2 == 0x02:
        pkcs1 = seq
    else:
        _, octets, _ = _der_read(seq, i2)
        _, pkcs1, _ = _der_read(octets, 0)
    j = 0
    _, _v, j = _der_read(pkcs1, j)
    _, n, j = _der_read(pkcs1, j)
    _, e, j = _der_read(pkcs1, j)
    _, d, j = _der_read(pkcs1, j)
    return int.from_bytes(n, "big"), int.from_bytes(e, "big"), int.from_bytes(d, "big")


def _parse_public(der):
    _, spki, _ = _der_read(der, 0)
    i = 0
    _, _alg, i = _der_read(spki, i)
    _, bits, i = _der_read(spki, i)
    if bits and bits[0] == 0:
        bits = bits[1:]
    _, rs, _ = _der_read(bits, 0)
    j = 0
    _, n, j = _der_read(rs, j)
    _, e, j = _der_read(rs, j)
    return int.from_bytes(n, "big"), int.from_bytes(e, "big")


_RSA_PRIV = None
_RSA_PUB = None


def _rsa_private():
    global _RSA_PRIV
    if _RSA_PRIV is None:
        _RSA_PRIV = _parse_private(base64.b64decode(RSA_PRIVATE_B64))
    return _RSA_PRIV


def _rsa_public():
    global _RSA_PUB
    if _RSA_PUB is None:
        _RSA_PUB = _parse_public(base64.b64decode(RSA_PUBLIC_B64))
    return _RSA_PUB


def rsa_encrypt_b64(msg):
    n, e = _rsa_public()
    k = (n.bit_length() + 7) // 8
    ps = bytearray()
    need = k - 3 - len(msg)
    if need < 8:
        raise ValueError("RSA 明文过长")
    while len(ps) < need:
        ps.append(random.randint(1, 255))
    eb = b"\x00\x02" + bytes(ps) + b"\x00" + msg
    return base64.b64encode(pow(int.from_bytes(eb, "big"), e, n)
                            .to_bytes(k, "big")).decode()


def rsa_decrypt_b64(s):
    n, _e, d = _rsa_private()
    k = (n.bit_length() + 7) // 8
    c = base64.b64decode(s)
    em = pow(int.from_bytes(c, "big"), d, n).to_bytes(k, "big")
    if em[0] != 0 or em[1] != 2:
        raise ValueError("RSA 解密填充异常")
    idx = em.find(b"\x00", 2)
    if idx < 0:
        raise ValueError("RSA 解密分隔符缺失")
    return em[idx + 1:]


# ============================== 设备与旧 ext.msg（保留旧版能力） ==============================
def _rc4(key, data):
    s = list(range(256))
    j = 0
    for i in range(256):
        j = (j + s[i] + key[i % len(key)]) & 0xFF
        s[i], s[j] = s[j], s[i]
    out = bytearray()
    i = j = 0
    for b in data:
        i = (i + 1) & 0xFF
        j = (j + s[i]) & 0xFF
        s[i], s[j] = s[j], s[i]
        out.append(b ^ s[(s[i] + s[j]) & 0xFF])
    return bytes(out)


def pwx_decrypt(msg):
    """旧版 ext.msg 解密：AES-CBC + 换位 + g-l 偏移 + RC4。"""
    if msg is None or len(msg) <= 16:
        raise ValueError("msg 长度不足")
    prefix = msg[:16]
    key_iv = prefix.encode("utf-8")
    inner = _pkcs7_unpad(aes_decrypt(base64.b64decode(msg[16:]), key_iv, key_iv))
    if not inner:
        raise ValueError("msg 解密失败")
    text = inner.decode("utf-8")
    chars = list(text)
    if len(chars) <= 32:
        raise ValueError("msg 长度不足")
    chars[23], chars[32] = chars[32], chars[23]
    fixed = "".join(chr(ord(c) - 6) if "g" <= c <= "l" else c for c in chars)
    if len(fixed) % 2 != 0 or not re.fullmatch(r"[0-9a-f]+", fixed):
        raise ValueError("msg hex 非法")
    return _rc4(prefix[:6].encode("utf-8"), bytes.fromhex(fixed)).decode("utf-8")


def parse_jiduo(msg):
    parts = pwx_decrypt(msg).split("@@@")
    if len(parts) != 5:
        raise ValueError("瓜子配置参数错误")
    pair = parts[1].split(",", 1)
    five = parts[4].split("$$$")
    if len(pair) != 2 or len(five) != 5:
        raise ValueError("瓜子配置参数错误")
    hnd = parts[3].replace("------->", "👉")
    if not hnd.endswith("👉"):
        hnd = "需要左滑确认指纹👉"
    return {"vle": pair[0], "wwn": pair[1], "grm": parts[2], "hnd": hnd,
            "zya": five[0], "nkw": five[1], "ztl": five[2], "wca": five[3],
            "mgg": five[4]}


# ============================== DoH（绕 DNS 污染） ==============================
_DOH_PROVIDERS = (
    ("dns.alidns.com", ("223.5.5.5", "223.6.6.6")),
    ("doh.pub", ("119.29.29.29", "119.28.28.28")),
    ("doh.360.cn", ("101.226.4.6", "218.30.118.6")),
    ("cloudflare-dns.com", ("1.1.1.1", "1.0.0.1")),
    ("dns.google", ("8.8.8.8", "8.8.4.4")),
)
_DOH_JSON = ("https://dns.alidns.com/resolve?name=%s&type=1",
             "https://doh.pub/dns-query?name=%s&type=A",
             "https://dns.google/resolve?name=%s&type=A",
             "https://cloudflare-dns.com/dns-query?name=%s&type=A")
_DOH_CACHE = {}
_DOH_FAIL = {}
_LOG_DIRS = ("/sdcard/Download", "/storage/emulated/0/Download", "/sdcard",
             "/storage/emulated/0", "/tmp")


def gz_log(msg):
    for d in _LOG_DIRS:
        try:
            if os.path.isdir(d):
                with open(os.path.join(d, "瓜子日志.txt"), "a",
                          encoding="utf-8") as f:
                    f.write("%s %s\n" % (time.strftime("%H:%M:%S"), msg))
                return
        except Exception:
            continue


def _build_dns_query(host, tid):
    q = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0)
    for part in host.split("."):
        q += bytes([len(part)]) + part.encode("ascii")
    q += b"\x00" + struct.pack(">HH", 1, 1)
    return q


def _parse_dns_full(data, tid):
    ips = []
    has_cname = False
    try:
        if len(data) < 12 or struct.unpack(">H", data[0:2])[0] != tid:
            return ips, has_cname
        off = 12
        qd, an = struct.unpack(">HH", data[4:8])
        for _ in range(qd):
            while True:
                ln = data[off]
                if ln == 0:
                    off += 1
                    break
                if ln & 0xC0 == 0xC0:
                    off += 2
                    break
                off += 1 + ln
            off += 4
        for _ in range(an):
            if data[off] & 0xC0 == 0xC0:
                off += 2
            else:
                while data[off] != 0:
                    off += 1 + data[off]
                off += 1
            rtype = struct.unpack(">H", data[off:off + 2])[0]
            rdlen = struct.unpack(">H", data[off + 8:off + 10])[0]
            off += 10
            if rtype == 5:
                has_cname = True
            if rtype == 1 and rdlen == 4:
                ip = socket.inet_ntoa(data[off:off + 4])
                if ip not in ips:
                    ips.append(ip)
            off += rdlen
    except Exception:
        pass
    return ips, has_cname


class _IPDoHConn(http.client.HTTPSConnection):
    def __init__(self, host, port=None, sni_host=None, **kw):
        self._sni_host = sni_host or host
        http.client.HTTPSConnection.__init__(self, host, port, **kw)

    def connect(self):
        self.sock = socket.create_connection(
            (self.host, self.port), self.timeout, self.source_address)
        if self._tunnel_host:
            self._tunnel()
        self.sock = self._context.wrap_socket(
            self.sock, server_hostname=self._sni_host)


class _IPDoHHandler(urllib.request.HTTPSHandler):
    def __init__(self, sni_host):
        urllib.request.HTTPSHandler.__init__(self)
        self.sni_host = sni_host

    def https_open(self, req):
        return self.do_open(_IPDoHConn, req, context=_CTX,
                            sni_host=self.sni_host)


def _doh_ip_resolve(host):
    tid = random.randint(0, 65535)
    q = base64.urlsafe_b64encode(
        _build_dns_query(host, tid)).decode("ascii").rstrip("=")
    suspicious = None
    for sni, ips in _DOH_PROVIDERS:
        opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), _IPDoHHandler(sni))
        for ip in ips:
            try:
                req = urllib.request.Request(
                    "https://%s/dns-query?dns=%s" % (ip, q),
                    headers={"Accept": "application/dns-message"})
                with opener.open(req, timeout=3) as resp:
                    got, has_cname = _parse_dns_full(resp.read(), tid)
                if got:
                    if has_cname or len(got) >= 2:
                        return got
                    if suspicious is None:
                        suspicious = got
            except Exception:
                continue
    return suspicious


class _DoHConn(http.client.HTTPSConnection):
    def connect(self):
        ips = doh_resolve(self.host)
        if not ips:
            http.client.HTTPSConnection.connect(self)
            return
        last = None
        for ip in ips[:4]:
            try:
                self.sock = socket.create_connection(
                    (ip, self.port), 8, self.source_address)
                if self._tunnel_host:
                    self._tunnel()
                self.sock = self._context.wrap_socket(
                    self.sock, server_hostname=self.host)
                return
            except Exception as e:
                last = e
                try:
                    if self.sock:
                        self.sock.close()
                except Exception:
                    pass
        if last:
            raise last
        http.client.HTTPSConnection.connect(self)


class _DoHHTTPSHandler(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_DoHConn, req, context=_CTX)


def doh_resolve(host):
    now = time.time()
    ent = _DOH_CACHE.get(host)
    if ent and ent[1] > now:
        return ent[0]
    if _DOH_FAIL.get(host, 0) > now:
        return None
    ips = _doh_ip_resolve(host)
    if not ips:
        ips = []
        late = []
        for tpl in _DOH_JSON:
            try:
                req = urllib.request.Request(
                    tpl % host, headers={"Accept": "application/dns-json"})
                with urllib.request.urlopen(req, timeout=5, context=_CTX) as resp:
                    data = json.loads(resp.read().decode("utf-8", "ignore"))
                ans = data.get("Answer") or []
                got = [str(a["data"]) for a in ans
                       if a.get("type") == 1 and a.get("data")]
                has_cname = any(a.get("type") == 5 for a in ans)
                for ip in got:
                    if ip not in ips and ip not in late:
                        (ips if has_cname else late).append(ip)
            except Exception:
                continue
        ips = ips + late
    if ips:
        _DOH_CACHE[host] = (ips, now + 600)
    else:
        _DOH_FAIL[host] = now + 60
    return ips


def _doh_opener():
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}), _DoHHTTPSHandler())


def detect_local_proxy(force=False):
    if _PROXY_PICKED[0]:
        return _PROXY_PICKED[0]
    if _PROXY_DONE[0] and not force:
        return None
    _PROXY_DONE[0] = True
    for port in PROXY_PORTS:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(0.4)
            s.connect(("127.0.0.1", port))
            s.close()
            _PROXY_PICKED[0] = "http://127.0.0.1:%d" % port
            break
        except Exception:
            continue
    return _PROXY_PICKED[0]


def _proxy_opener(proxy):
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy}))


# ============================== 内嵌 HLS 代理（绕播放器 UA 过滤） ==============================
class _EmbeddedProxyHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _reply(self, code, body, ctype):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        try:
            self.wfile.write(body)
        except Exception:
            pass

    def do_GET(self):
        sp = getattr(self.server, "spider", None)
        if sp is None:
            return self._reply(503, "proxy not ready", "text/plain")
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        media_url = (q.get("url") or [None])[0]
        action = (q.get("action") or ["ts"])[0]
        if not media_url or not media_url.startswith("http"):
            return self._reply(400, "missing url", "text/plain")
        host = urllib.parse.urlsplit(media_url).netloc.lower()
        if not sp._is_proxy_allowed_host(host):
            return self._reply(403, "forbidden host", "text/plain")
        r = sp._fetch_media(media_url)
        if r is None:
            return self._reply(502, "upstream error", "text/plain")
        status, headers, body = r
        if status != 200:
            return self._reply(status, "upstream %d" % status, "text/plain")
        if action == "m3u8":
            text = body.decode("utf-8", "replace")
            return self._reply(200, sp._rewrite_m3u8(text, media_url),
                               "application/vnd.apple.mpegurl")
        return self._reply(200, body, sp._sniff_media(
            body, media_url, (headers or {}).get("Content-Type", "")))


# ============================== 主体 ==============================
class Spider(_BaseSpider):
    USE_HLS_PROXY = True
    _UA_BLOCKED_HOSTS = ("vd.wmvbo.com", "wmvbo.com")
    _DECOY_HOSTS = ("wanglaoshi.xn--fiqs8s",)
    _UA_PROBE_TTL = 1800
    _PROXY_OK_TTL = 600
    _PROXY_BAD_TTL = 10
    _PROXY_CANDIDATE_PORTS = (9978, 9979, 9980, 9999, 8964, 8965)
    _EMBEDDED_PROXY_HOST = "127.0.0.1"

    def __init__(self, *args, **kwargs):
        try:
            _BaseSpider.__init__(self)
        except Exception:
            pass
        self.hosts = list(HOSTS)
        self._host_index = 0
        self._bad_hosts = {}           # host -> 跳过截止时间
        self._profile_idx = 0
        self._profile_ok = {}          # profile_idx -> 成功次数
        self.token = ""
        self.token_id = ""
        self.token_time = 0
        self.device_new_key = ""
        self.device_old_key = ""
        self._device_scheme = ""
        self._auth_lock = threading.Lock()
        self._cache = {}
        self._nav_cache = None
        self._uri_lines = {}
        self.proxy_str = ""
        self.use_proxy = True
        self.play_ref = PLAY_REFERER
        self.phone_model = DEFAULT_PHONE_MODEL
        self._meta_loaded = False
        self.jiduo = dict(DEFAULT_JIDUO)
        # HLS 本地代理状态
        self._ua_probe_cache = {}
        self._proxy_cache = {}
        self._embedded_proxy_base = ""
        self._embedded_proxy_lock = threading.Lock()
        self._protected_hosts = set(self._UA_BLOCKED_HOSTS)
        self._init_budget_deadline = 0
        self._call_deadline = 0
        self._auth_block_until = 0
        ext = ""
        if args and args[0] is not None:
            ext = args[0]
        if "ext" in kwargs:
            ext = kwargs["ext"]
        if "extend" in kwargs:
            ext = kwargs["extend"]
        self.init(ext)

    # -------------------- 壳接口 --------------------
    def getName(self, *args, **kwargs):
        return "瓜子影视"

    def getDependence(self, *args, **kwargs):
        return ""

    def setExtendInfo(self, extend=""):
        """部分壳用 setExtendInfo 下发 ext，这里等价于 init。"""
        try:
            self.init(extend)
        except Exception:
            pass

    def isVideoFormat(self, url, *args, **kwargs):
        # 直链无扩展名，必须按 URL 判断为视频，否则壳一直等解析
        return bool(url) and str(url).startswith("http")

    def manualVideoCheck(self, *args, **kwargs):
        return False

    def init(self, extend=""):
        cfg = {}
        if extend:
            try:
                cfg = json.loads(extend) if isinstance(extend, str) else dict(extend)
            except Exception:
                cfg = {}
        if not isinstance(cfg, dict):
            cfg = {}
        for key, attr in (("code", "code"), ("Version", "version"),
                          ("Ver", "ver"), ("PackageName", "packagename")):
            v = _clean_str(cfg.get(key))
            if v:
                prof = dict(HEADER_PROFILES[0])
                prof[key.lower() if key != "Version" else "version"] = v
                HEADER_PROFILES[0] = prof
        sites = _clean_str(cfg.get("sites") or cfg.get("host"))
        if sites:
            lst = [x.strip().rstrip("/") for x in sites.split(",") if x.strip()]
            if lst:
                self.hosts = lst
        proxy = _clean_str(cfg.get("proxy"))
        self.proxy_str = (proxy if "://" in proxy else "http://" + proxy) if proxy \
            else (detect_local_proxy() or "")
        if "use_proxy" in cfg:
            self.use_proxy = bool(cfg.get("use_proxy"))
            self.USE_HLS_PROXY = self.use_proxy
        if cfg.get("msg"):
            try:
                self.jiduo = parse_jiduo(str(cfg["msg"]))
            except Exception:
                self.jiduo = dict(DEFAULT_JIDUO)
        self._load_device()
        self._init_budget_deadline = time.time() + 45
        return self.getName()

    # -------------------- 设备身份 --------------------
    def _android_id(self):
        try:
            from java import jclass as _jc
            app = _jc("com.chaquo.python.Python").getPlatform().getApplication()
            aid = _jc("android.provider.Settings$Secure").getString(
                app.getContentResolver(), "android_id")
            if aid:
                return str(aid)
        except Exception:
            pass
        return FALLBACK_ANDROID_ID

    def _real_phone_model(self):
        try:
            from java import jclass as _jc
            build = _jc("android.os.Build")
            model = ("%s-%s" % (build.MANUFACTURER, build.MODEL)).lower()
            if model.strip("-"):
                self.phone_model = model
        except Exception:
            pass
        return self.phone_model

    def _new_key_ms(self):
        now_ms = int(time.time() * 1000)
        return hashlib.sha1(
            (str(now_ms) + self._android_id()).encode("utf-8")
        ).hexdigest().upper()

    def _new_key_uuid(self):
        return hashlib.sha1(str(uuid.uuid4()).encode("utf-8")).hexdigest().upper()

    def _old_key(self, style="aw"):
        """18 字节设备串；style=aw 按嗷呜 dex，style=gz 按 csp_Gz360。"""
        if style == "gz":
            buf = (_int4(int(time.time()))
                   + _int4(random.randint(-0x80000000, 0x7FFFFFFF))
                   + bytes([3, 0])
                   + _int4(_java_hash(self._android_id())))
            mac = hmac.new(HMAC_KEY, buf, hashlib.sha1).digest()
            buf += _int4(_java_hash(base64.b64encode(mac).decode()))
        else:
            rnd_hex = bytes(random.getrandbits(8) for _ in range(8)).hex()
            buf = (_int4(int(time.time()))
                   + _int4(random.randint(-0x80000000, 0x7FFFFFFF))
                   + bytes([3, 0])
                   + _int4(_java_hash(rnd_hex)))
            mac = hmac.new(HMAC_KEY, buf, hashlib.sha1).digest()
            buf += _int4(_java_hash(mac.hex()))
        return buf

    def _schemes(self):
        """候选设备方案：(new_key, old_key, 编码, 记忆标签)。"""
        try:
            remembered = self._device_scheme
        except Exception:
            remembered = ""
        nk_ms = self._new_key_ms()
        nk_uuid = self._new_key_uuid()
        out = []
        if remembered == "501":        # 3.0.6.5 渠道 + base64 设备串
            out.append((nk_uuid, base64.b64encode(self._old_key("gz")).decode(),
                        "b64", "501"))
            out.append((self._new_key_ms(),
                        self._old_key("aw").hex().lower(), "hex", "aw"))
        elif remembered == "aw":       # 嗷呜：hex 设备串
            out.append((nk_ms, self._old_key("aw").hex().lower(), "hex", "aw"))
            out.append((nk_uuid, base64.b64encode(self._old_key("gz")).decode(),
                        "b64", "501"))
        else:
            out.append((nk_ms, self._old_key("aw").hex().lower(), "hex", "aw"))
            out.append((nk_uuid, base64.b64encode(self._old_key("gz")).decode(),
                        "b64", "501"))
            out.append((nk_ms, base64.b64encode(self._old_key("aw")).decode(),
                        "b64", "aw"))
            out.append((nk_uuid, LEGACY_OLD_KEY, "b64", "legacy"))
        return out

    def _device_paths(self):
        dirs = ("/sdcard/Download", "/storage/emulated/0/Download", "/sdcard",
                "/storage/emulated/0", "/tmp",
                os.path.dirname(os.path.abspath(__file__)))
        out = []
        for d in dirs:
            try:
                if os.path.isdir(d):
                    out.append(os.path.join(d, "guazi_device.json"))
            except Exception:
                continue
        return out

    def _load_device(self):
        if self.device_new_key and self.device_old_key:
            return
        for p in self._device_paths():
            try:
                if not os.path.isfile(p):
                    continue
                with open(p, "r", encoding="utf-8") as f:
                    d = json.load(f)
                if d.get("new_key") and d.get("old_key"):
                    self.device_new_key = d["new_key"]
                    self.device_old_key = d["old_key"]
                    self.token = d.get("token", "") or ""
                    self.token_id = d.get("token_id", "") or ""
                    self.token_time = int(d.get("token_time") or 0)
                    self._device_scheme = d.get("scheme", "") or ""
                    return
            except Exception:
                continue

    def _save_device(self):
        data = {"new_key": self.device_new_key,
                "old_key": self.device_old_key,
                "token": self.token, "token_id": self.token_id,
                "token_time": self.token_time,
                "scheme": self._device_scheme}
        for p in self._device_paths():
            try:
                with open(p, "w", encoding="utf-8") as f:
                    json.dump(data, f)
                return
            except Exception:
                continue

    # -------------------- 传输层 --------------------
    def _plain_open(self, req, timeout):
        return urllib.request.build_opener().open(req, timeout=timeout)

    def _post_once(self, opener, url, headers, form, timeout):
        data = urllib.parse.urlencode(form).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers,
                                     method="POST")
        try:
            resp = opener.open(req, timeout=timeout)
            code = int(getattr(resp, "status", 200))
            hdrs = dict(getattr(resp, "headers", {}) or {})
            body = resp.read()
        except urllib.error.HTTPError as he:
            code = int(he.code)
            hdrs = dict(he.headers or {})
            body = he.read()
        if (hdrs.get("Content-Encoding") or "").lower() == "gzip" \
                or body[:2] == b"\x1f\x8b":
            try:
                body = gzip.decompress(body)
            except Exception:
                pass
        return code, body

    def _http_post(self, url, headers, form, timeout=None):
        """返回 (status, bytes)；全部通道失败返回 (None, b"")。"""
        timeout = timeout or (API_CONNECT_TIMEOUT + API_READ_TIMEOUT)
        channels = []
        if self.proxy_str:
            channels.append(("proxy", _proxy_opener(self.proxy_str)))
        channels.append(("plain", urllib.request.build_opener()))
        channels.append(("doh", _doh_opener()))
        if self.proxy_str:
            channels.append(("plain2", urllib.request.build_opener()))
        for name, opener in channels:
            try:
                return self._post_once(opener, url, headers, form, timeout)
            except Exception as e:
                gz_log("post %s %s fail: %s" % (
                    name, url.split("/")[2] if "//" in url else url, str(e)[:90]))
                continue
        return None, b""

    def _http_get(self, url, headers=None, timeout=15, limit=None, follow=True):
        """GET，可限制读取长度；返回 (status, headers, body) 或 (None,{},b"")。"""
        headers = dict(headers or {})
        opener = _doh_opener() if not self.proxy_str else _proxy_opener(self.proxy_str)
        for _ in range(4 if follow else 1):
            try:
                req = urllib.request.Request(url, headers=headers, method="GET")
                resp = opener.open(req, timeout=timeout)
                code = int(getattr(resp, "status", 200))
                hdrs = dict(getattr(resp, "headers", {}) or {})
                body = resp.read(limit) if limit else resp.read()
            except urllib.error.HTTPError as he:
                code = int(he.code)
                hdrs = dict(he.headers or {})
                body = he.read(limit) if limit else he.read()
            except Exception:
                try:
                    resp = urllib.request.build_opener().open(
                        urllib.request.Request(url, headers=headers), timeout=timeout)
                    code = int(getattr(resp, "status", 200))
                    hdrs = dict(getattr(resp, "headers", {}) or {})
                    body = resp.read(limit) if limit else resp.read()
                except Exception:
                    return None, {}, b""
            if code in (301, 302, 303, 307, 308) and follow:
                loc = hdrs.get("Location") or ""
                if not loc:
                    return code, hdrs, body
                url = urllib.parse.urljoin(url, loc)
                continue
            return code, hdrs, body
        return code, hdrs, body

    def _raw_get(self, url, headers=None, timeout=20, limit=None):
        """http.client 直连 GET（不自动跟随重定向，用于媒体探测/代理回源）。"""
        u = urllib.parse.urlsplit(url)
        host = u.hostname
        if not host:
            return None
        port = u.port or (443 if u.scheme == "https" else 80)
        path = (u.path or "/") + (("?" + u.query) if u.query else "")
        try:
            if u.scheme == "https":
                conn = http.client.HTTPSConnection(host, port, timeout=timeout,
                                                   context=_CTX)
            else:
                conn = http.client.HTTPConnection(host, port, timeout=timeout)
            conn.request("GET", path, headers=headers or {})
            resp = conn.getresponse()
            body = resp.read(limit) if limit else resp.read()
            hdrs = dict(resp.getheaders() or {})
            status = resp.status
            try:
                conn.close()
            except Exception:
                pass
            return status, hdrs, body
        except Exception:
            return None

    # -------------------- 加密信封 --------------------
    def _profile_order(self):
        order = [self._profile_idx] + [i for i in range(len(HEADER_PROFILES))
                                       if i != self._profile_idx]
        return order

    def _headers(self, profile_idx, host):
        prof = HEADER_PROFILES[profile_idx]
        return {
            "Cache-Control": "no-cache",
            "lang": "zh_cn",
            "User-Agent": HDR_UA,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "code": prof["code"],
            "Version": prof["version"],
            "PackageName": prof["packagename"],
            "Ver": prof["ver"],
            "api-ver": prof["ver"],
            "Referer": host,
            "Accept-Encoding": "gzip",
        }

    def _hosts_ordered(self):
        now = time.time()
        good = [h for h in self.hosts
                if self._bad_hosts.get(h, 0) <= now]
        if not good:
            good = list(self.hosts)
        # 上次成功的域名优先
        if self._host_index < len(self.hosts) and self.hosts[self._host_index] in good:
            first = self.hosts[self._host_index]
            good = [first] + [h for h in good if h != first]
        return good

    def _post_envelope(self, profile_idx, path, params):
        aes_key = _rand16()
        aes_iv = _rand16()
        plain = json.dumps(params, ensure_ascii=False,
                           separators=(",", ":")).encode("utf-8")
        request_key = _hex_upper(aes_encrypt(plain, aes_key.encode(),
                                             aes_iv.encode()))
        keys = rsa_encrypt_b64(json.dumps(
            {"key": aes_key, "iv": aes_iv},
            separators=(",", ":")).encode("utf-8"))
        t = str(int(time.time()))
        sign_src = ("token_id=,token=%s,phone_type=1,request_key=%s,"
                    "app_id=1,time=%s,keys=%s%s"
                    % (self.token, request_key, t, keys, SIGN_SALT))
        form = [("token_id", ""), ("token", self.token), ("phone_type", "1"),
                ("request_key", request_key), ("app_id", "1"), ("time", t),
                ("keys", keys), ("signature", _md5_upper(sign_src)),
                ("phone_model", self._real_phone_model()),
                ("ad_version", "1")]
        ordered = self._hosts_ordered()[:6]
        for host in ordered:
            if self._call_deadline and time.time() > self._call_deadline:
                break
            headers = self._headers(profile_idx, host)
            status, body = self._http_post(host + path, headers, form)
            if status is None:
                self._bad_hosts[host] = time.time() + 120
                continue
            try:
                obj = json.loads(body.decode("utf-8", "ignore"))
            except Exception:
                continue
            if not isinstance(obj, dict):
                continue
            try:
                code = int(obj.get("code") or 0)
            except Exception:
                code = 0
            self._host_index = self.hosts.index(host) if host in self.hosts else 0
            return code, obj
        return None, None

    def _envelope(self, path, params, allow_profile_switch=True):
        last = (None, None)
        profiles = self._profile_order() if allow_profile_switch else [self._profile_idx]
        for pi in profiles:
            code, obj = self._post_envelope(pi, path, params)
            if code is None:
                last = (code, obj)
                continue
            if code == 200:
                self._profile_idx = pi
                return code, obj
            last = (code, obj)
            if code in (401, 403):
                continue
            return code, obj
        return last

    def _unwrap(self, outer):
        data = (outer or {}).get("data") if isinstance(outer, dict) else None
        if not isinstance(data, dict):
            return None
        if not data.get("response_key"):
            return data
        try:
            info = json.loads(rsa_decrypt_b64(data.get("keys") or "")
                              .decode("utf-8", "ignore"))
            key = str(info.get("key") or "").encode("utf-8")
            iv = str(info.get("iv") or "").encode("utf-8")
            plain = aes_decrypt(bytes.fromhex(data["response_key"]), key, iv)
            return json.loads(plain.decode("utf-8", "ignore"))
        except Exception:
            return None

    def _apply_auth(self, data):
        if isinstance(data, dict) and data.get("token"):
            self.token = str(data["token"])
            if data.get("app_user_id"):
                self.token_id = str(data["app_user_id"])
            self.token_time = int(time.time() * 1000)
            self._save_device()
            return True
        return False

    def _ensure_auth(self, force=False):
        if not self._auth_lock.acquire(False):
            return False
        try:
            now_ms = int(time.time() * 1000)
            if not force and self.token and now_ms - self.token_time < TOKEN_TTL_MS:
                return True
            if not force and self._auth_block_until > time.time():
                return False
            self._call_deadline = time.time() + 25
            self._load_device()
            if self.token:
                code, outer = self._envelope(
                    "/App/Authentication/Authenticator/refresh", {}, False)
                if code == 200 and self._apply_auth(self._unwrap(outer)):
                    return True
                self.token = ""
            # 已记住的设备先用 refresh/signIn；再尝试各设备派生方案
            schemes = []
            if self.device_new_key and self.device_old_key:
                schemes.append((self.device_new_key, self.device_old_key,
                                "", self._device_scheme or "saved"))
            schemes.extend(self._schemes())
            tried = set()
            for nk, ok, _enc, tag in schemes:
                if (nk, ok) in tried:
                    continue
                tried.add((nk, ok))
                if time.time() > self._init_budget_deadline:
                    break
                params = {"new_key": nk, "old_key": ok}
                code, outer = self._envelope(
                    "/App/Authentication/Device/signIn", params, True)
                if code == 200 and self._apply_auth(self._unwrap(outer)):
                    self.device_new_key, self.device_old_key = nk, ok
                    self._device_scheme = "501" if tag == "501" else (
                        "aw" if tag in ("aw", "saved") else tag)
                    self._save_device()
                    return True
                if code == 403:
                    params["recommend_id"] = ""
                    code2, outer2 = self._envelope(
                        "/App/Authentication/Device/signUp", params, True)
                    if code2 == 200 and self._apply_auth(self._unwrap(outer2)):
                        self.device_new_key, self.device_old_key = nk, ok
                        self._device_scheme = "501" if tag == "501" else (
                            "aw" if tag in ("aw", "saved") else tag)
                        self._save_device()
                        return True
            if not self.token:
                self._auth_block_until = time.time() + 60
            return bool(self.token)
        finally:
            self._call_deadline = 0
            self._auth_lock.release()

    def _api(self, path, params, ttl=0):
        cache_key = None
        if ttl:
            cache_key = path + "|" + json.dumps(params, sort_keys=True,
                                                ensure_ascii=False)
            hit = self._cache.get(cache_key)
            if hit and time.time() - hit[1] < ttl:
                return hit[0]
        if not self._ensure_auth() and not self.token:
            return None
        for attempt in range(2):
            code, outer = self._envelope(path, params)
            if code == 200:
                data = self._unwrap(outer)
                if ttl and data is not None:
                    self._cache[cache_key] = (data, time.time())
                return data
            if code in (401, 403) and attempt == 0:
                self.token = ""
                self._ensure_auth(force=True)
                continue
            gz_log("api %s code=%s" % (path, code))
            return None
        return None

    def _ensure_meta(self):
        if self._meta_loaded:
            return
        self._meta_loaded = True
        try:
            info = self._api("/App/UserInfo/getUserInfo", {}, 600)
            ref = _clean_str((info or {}).get("playRef"))
            if ref.startswith("http"):
                self.play_ref = ref
        except Exception:
            pass

    # -------------------- 列表项 --------------------
    @staticmethod
    def _pick(d, keys):
        for k in keys:
            v = d.get(k)
            if isinstance(v, (str, int, float)) and str(v).strip():
                return str(v).strip()
        return ""

    def _img(self, pic, host=None):
        p = str(pic or "").strip().replace("\\/", "/").replace("\\", "")
        if not p:
            return ""
        if p.startswith("//"):
            p = "https:" + p
        elif p.startswith("/"):
            p = (host or self.hosts[0]).rstrip("/") + p
        elif not p.lower().startswith("http"):
            p = (host or self.hosts[0]).rstrip("/") + "/" + p.lstrip("/")
        # 经图床代理回源，绕开海报域名 DNS 污染；代理后目标图不带协议头
        if IMG_PROXY and p.lower().startswith("http"):
            src = re.sub(r"^https?://", "", p, flags=re.I)
            p = IMG_PROXY + urllib.parse.quote(src, safe="/:")
        # 拼 @User-Agent 以通过图片 CDN 的防盗链（老版做法）
        if "@User-Agent=" not in p:
            p += "@User-Agent=Dalvik/2.1.0"
        return p

    def _iter_items(self, obj):
        found = []

        def walk(o):
            if isinstance(o, dict):
                for v in o.values():
                    walk(v)
            elif isinstance(o, list):
                if o and all(isinstance(x, dict) for x in o[:3]):
                    first = o[0]
                    has_id = any(first.get(k) for k in
                                 ("vod_id", "c_id", "id", "vid"))
                    has_name = any(first.get(k) for k in
                                   ("vod_name", "c_name", "name", "title"))
                    if has_id and has_name:
                        found.append(o)
                        return
                for v in o:
                    walk(v)

        walk(obj)
        return found

    def _vod_item(self, it):
        """与原版一致：vod_id 带集数（id/continu），备注“品牌更新至N集”。"""
        vid = self._pick(it, ("vod_id", "c_id", "id", "vid"))
        name = self._pick(it, ("vod_name", "c_name", "name", "title", "vod_title"))
        if not vid or not name:
            return None
        tags = str(it.get("tags") or "")
        if ADULT_RE.search(tags):
            return None
        try:
            continu = int(it.get("vod_continu") or 0)
        except Exception:
            continu = 0
        d_type = _clean_str(it.get("d_type"))
        if d_type not in _EPISODE_TYPES and continu == 0:
            continu = 1
        pic = self._pick(it, ("vod_pic", "c_pic", "pic", "vod_pic_thumb",
                              "img", "cover", "vod_pic_slide"))
        wwn = self.jiduo.get("wwn") or ""
        return {"vod_id": "%s/%d" % (vid, continu), "vod_name": name,
                "vod_pic": self._img(pic),
                "vod_remarks": "%s更新至%d集" % (wwn, continu) if wwn
                else "更新至%d集" % continu}

    def _vod_list(self, obj):
        out = []
        seen = set()
        for arr in self._iter_items(obj):
            for it in arr:
                if not isinstance(it, dict):
                    continue
                item = self._vod_item(it)
                if not item:
                    continue
                key = item["vod_id"] or item["vod_name"]
                if key in seen:
                    continue
                seen.add(key)
                out.append(item)
        return out

    # -------------------- 导航/筛选 --------------------
    def _local_home(self):
        classes = [{"type_id": t, "type_name": n} for t, n in CATEGORIES]
        years = [(str(y), str(y)) for y in range(time.localtime().tm_year,
                                                 time.localtime().tm_year - 11,
                                                 -1)]
        filters = {}
        for tid, _name in CATEGORIES:
            fl = []
            if tid in SUBS:
                fl.append({"key": "sub", "name": "类型",
                           "value": [{"n": n, "v": v} for v, n in SUBS[tid]]})
            fl.append({"key": "area", "name": "地区",
                       "value": [{"n": n, "v": v} for v, n in AREAS]})
            fl.append({"key": "year", "name": "年份",
                       "value": [{"n": "全部", "v": "0"}] +
                                [{"n": y, "v": y} for y, _ in years]})
            fl.append({"key": "sort", "name": "排序",
                       "value": [{"n": n, "v": v} for v, n in SORTS]})
            filters[tid] = fl
        return {"class": classes, "filters": filters}

    def _load_nav(self):
        if self._nav_cache is not None:
            return self._nav_cache
        for path in ("/App/Resource/Config/getVodNav",
                     "/App/Resource/Config/getNav"):
            obj = self._api(path, {}, 600)
            if not obj:
                continue
            classes, filters = self._parse_nav(obj)
            if len(classes) >= 2:
                self._nav_cache = (classes, filters)
                return self._nav_cache
        self._nav_cache = False
        return self._nav_cache

    def _parse_nav(self, obj):
        classes = []
        filters = {}

        def flatten(o):
            if isinstance(o, dict):
                for v in o.values():
                    for x in flatten(v):
                        yield x
            elif isinstance(o, list):
                for v in o:
                    if isinstance(v, dict):
                        yield v
                    else:
                        for x in flatten(v):
                            yield x

        for it in flatten(obj):
            tid = it.get("type_id") or it.get("tid") or it.get("nav_id")
            tname = it.get("type_name") or it.get("nav_name") or it.get("name")
            if tid is None or not tname or not str(tid).isdigit():
                continue
            cid = str(tid)
            groups = it.get("filter") or it.get("filters") or it.get("extend") or []
            items = []
            if isinstance(groups, list):
                for g in groups:
                    if not isinstance(g, dict):
                        continue
                    key = g.get("key") or g.get("k")
                    vals = g.get("value") or g.get("values") or g.get("list")
                    if not key or not isinstance(vals, list):
                        continue
                    arr = []
                    for v in vals:
                        if not isinstance(v, dict):
                            continue
                        n = v.get("n") or v.get("name") or v.get("show_name")
                        val = v.get("v")
                        if val is None:
                            val = v.get("value")
                        if n is None or val is None:
                            continue
                        arr.append({"n": str(n), "v": str(val)})
                    if arr:
                        items.append({"key": str(key),
                                      "name": str(g.get("name") or key),
                                      "value": arr})
            if items:
                filters[cid] = items
            classes.append({"type_id": cid, "type_name": str(tname)})
        seen = set()
        uniq = []
        for c in classes:
            if c["type_id"] in seen:
                continue
            seen.add(c["type_id"])
            uniq.append(c)
        return uniq, filters

    # -------------------- 线路/剧集 --------------------
    def _lines(self, vid):
        if vid in self._uri_lines:
            return self._uri_lines[vid]
        groups = []
        # 1) 一次给出全部线路
        try:
            obj = self._api("/App/Resource/Vod/vurlDetail", {
                "vod_id": vid, "token_id": self.token_id,
                "token": self.token, "mobile_time": str(int(time.time())),
            }, 60)
            groups = self._parse_groups(obj)
        except Exception:
            groups = []
        # 2) Vurl/show 逐条枚举（与 App 的 vurl_cloud_id 维度一致）
        if not groups:
            for cid in ("2", "1", "3", "4"):
                obj = self._api("/App/Resource/Vurl/show",
                                {"vurl_cloud_id": cid, "vod_d_id": vid}, 60)
                g = self._parse_groups(obj)
                if not g:
                    continue
                for it in g:
                    it["cid"] = cid
                    if not it.get("name"):
                        it["name"] = "线路" + cid
                groups.extend(g)
                if cid == "2":
                    break
        seen = set()
        out = []
        for g in groups:
            eps = g.get("eps") or []
            if not eps:
                continue
            sig = hashlib.md5("#".join(
                "%s:%s" % (q, p) for e in eps for q, p in e["cands"]
            ).encode("utf-8")).hexdigest()
            if sig in seen:
                continue
            seen.add(sig)
            out.append(g)
        for i, g in enumerate(out):
            if not g.get("name"):
                g["name"] = "线路%d" % (i + 1)
        self._uri_lines[vid] = out
        return out

    def _parse_groups(self, obj):
        groups = []

        def cands_of(play):
            """每个 play 键就是一条线路/一个清晰度（保持 App 原样，不合并）。"""
            items = []
            if isinstance(play, dict):
                for k, v in play.items():
                    p = ""
                    if isinstance(v, dict):
                        p = str(v.get("param") or v.get("url") or "")
                    elif isinstance(v, str):
                        p = v
                    p = _sanitize(p)
                    if p:
                        items.append((str(k), _qnum(k), p))
            elif isinstance(play, str):
                p = _sanitize(play)
                if p:
                    items.append(("", 0, p))
            return items

        def walk(o, ctx):
            if isinstance(o, dict):
                play = o.get("play")
                if play:
                    title = (o.get("title") or o.get("name") or o.get("episode")
                             or o.get("vod_name") or "")
                    for line_name, q, p in cands_of(play):
                        groups.append({
                            "name": line_name or ctx.get("name") or "",
                            "cid": ctx.get("cid"),
                            "eps": [{"name": str(title), "cands": [(q, p)]}],
                        })
                    return
                nctx = dict(ctx)
                for k in ("name", "cloud_name", "vurl_cloud_name", "vurl_name",
                          "source_name", "title"):
                    if isinstance(o.get(k), str) and o.get(k):
                        nctx["name"] = o.get(k)
                        break
                if o.get("vurl_cloud_id") is not None:
                    nctx["cid"] = o.get("vurl_cloud_id")
                for v in o.values():
                    walk(v, nctx)
            elif isinstance(o, list):
                for v in o:
                    walk(v, ctx)

        walk(obj, {})
        merged = {}
        order = []
        for g in groups:
            key = "%s|%s" % (g.get("cid"), g.get("name") or "")
            if key not in merged:
                merged[key] = {"name": g.get("name") or "",
                               "cid": g.get("cid"), "eps": []}
                order.append(key)
            merged[key]["eps"].extend(g["eps"])
        return [merged[k] for k in order]

    # -------------------- 壳接口 --------------------
    def _home_recommend(self):
        """原版首页推荐：indexList tid=1、按 d_hits 取前 12 条。"""
        self._ensure_meta()
        data = self._api("/App/IndexList/indexList", {
            "area": "0", "year": "0", "pageSize": "30", "sort": "d_hits",
            "page": "1", "tid": "1"}, 300)
        items = self._vod_list(data)[:12]
        if not items:
            # 推荐位改版时才回退到 choiceList
            items = self._vod_list(
                self._api("/App/IndexList/choiceList", {"pid": "1"}, 300))
        return items

    def homeContent(self, *args, **kwargs):
        base = self._local_home()
        nav = self._load_nav()
        if nav:
            _classes, filters = nav
            # 分类保留原版 11 项；筛选优先用 App 下发的真实选项
            for tid, fl in filters.items():
                if fl:
                    base["filters"][tid] = fl
        try:
            base["list"] = self._home_recommend()
        except Exception:
            base["list"] = []
        return base

    home = homeContent

    def homeVideoContent(self, *args, **kwargs):
        try:
            return {"list": self._home_recommend()}
        except Exception:
            return {"list": []}

    homeVod = homeVideoContent

    def _cat_params(self, tid, page, extend):
        return {
            "area": _clean_str(extend.get("area")) or "0",
            "year": _clean_str(extend.get("year")) or "0",
            "pageSize": "30",
            "sort": _clean_str(extend.get("sort")) or "d_id",
            "sub": _clean_str(extend.get("sub")) or "0",
            "page": str(page),
            "tid": str(tid),
        }

    def categoryContent(self, *args, **kwargs):
        tid, pg, extend = "1", 1, {}
        if args:
            if len(args) > 0 and args[0] is not None:
                tid = args[0]
            if len(args) > 1 and args[1] is not None:
                pg = args[1]
            if len(args) > 3 and isinstance(args[3], dict):
                extend = args[3]
            elif len(args) > 2 and isinstance(args[2], dict):
                extend = args[2]
        for k in ("tid", "type_id"):
            if k in kwargs and kwargs[k] is not None:
                tid = kwargs[k]
        for k in ("pg", "page"):
            if k in kwargs and kwargs[k] is not None:
                pg = kwargs[k]
        if isinstance(kwargs.get("extend"), dict):
            extend = kwargs["extend"]
        extend = extend if isinstance(extend, dict) else {}
        try:
            page = max(1, int(pg))
        except Exception:
            page = 1
        tid = _clean_str(tid) or "1"
        paths = ["/App/IndexList/indexList"]
        if tid == "64":
            paths = ["/App/Resource/ShortDramaChannel/showList",
                     "/App/Resource/Vod/microVodList"] + paths
        for path in paths:
            data = self._api(path, self._cat_params(tid, page, extend), 300)
            items = self._vod_list(data) if data else []
            if items:
                total = 0
                if isinstance(data, dict):
                    try:
                        total = int(data.get("total") or 0)
                    except Exception:
                        total = 0
                pagecount = max(page, (total + 29) // 30) if total else 9999
                return {"list": items, "page": page, "pagecount": pagecount,
                        "limit": 30, "total": total or 999999}
        return {"list": [], "page": page, "pagecount": page, "limit": 30,
                "total": 0}

    category = categoryContent

    def detailContent(self, *args, **kwargs):
        ids = None
        if args:
            ids = args[0]
        if "ids" in kwargs:
            ids = kwargs["ids"]
        if isinstance(ids, (list, tuple)):
            vid = _clean_str(ids[0]) if ids else ""
        else:
            vid = _clean_str(ids)
        vid = vid.split("/")[0]
        if not vid:
            return {"list": []}
        info = self._api("/App/IndexPlay/playInfo", {
            "token_id": self.token_id, "vod_id": vid,
            "mobile_time": str(int(time.time())), "token": self.token,
        }, 120) or {}
        vi = info.get("vodInfo") if isinstance(info, dict) else None
        if not isinstance(vi, dict) or not vi:
            # 原版行为：拿不到 vodInfo 视为无详情
            return {"list": []}
        lines = self._lines(vid)
        play_from, play_url = [], []
        grm = self.jiduo.get("grm") or ""
        for ln in lines:
            eps = []
            for idx, ep in enumerate(ln.get("eps") or []):
                name = _sanitize(ep.get("name")) or ("第%d集" % (idx + 1))
                cands = []
                for q, p in (ep.get("cands") or []):
                    # showOne 的 resolution 沿用原版 "param||分辨率" 语法
                    if q >= 240 and "||" not in p:
                        p = p + "||" + str(q)
                    cands.append([q, p])
                best = cands[0][0] if cands else 0
                payload = {"v": 2, "vid": vid, "q": best, "n": name,
                           "i": idx, "c": cands}
                b64 = base64.b64encode(json.dumps(
                    payload, separators=(",", ":")).encode("utf-8")).decode()
                eps.append(name + "$" + b64)
            if eps:
                line_name = _sanitize(ln.get("name"))
                if grm and line_name:
                    src = "%s-%s" % (grm, line_name)
                else:
                    src = grm or line_name or "线路%d" % (len(play_from) + 1)
                play_from.append(src)
                play_url.append("#".join(eps))
        item = {
            "vod_id": vid,
            "vod_name": _clean_str(vi.get("vod_name")),
            "vod_pic": self._img(vi.get("vod_pic")),
            "vod_year": _clean_str(vi.get("vod_year") or vi.get("vod_addtime")),
            "vod_area": _clean_str(vi.get("vod_area")),
            "vod_actor": _clean_str(vi.get("vod_actor")),
            "vod_director": _clean_str(vi.get("vod_director")),
            "vod_remarks": _clean_str(vi.get("new_continue")),
            "vod_content": (self.jiduo.get("hnd") or "") + _clean_str(
                vi.get("vod_use_content") or vi.get("vod_content")),
            "vod_play_from": "$$$".join(play_from),
            "vod_play_url": "$$$".join(play_url),
        }
        if not play_url:
            item["vod_remarks"] = item["vod_remarks"] or "暂无片源"
        return {"list": [item]}

    detail = detailContent

    def searchContent(self, *args, **kwargs):
        key, pg = "", 1
        if args:
            key = args[0] if len(args) > 0 and args[0] is not None else ""
            if len(args) > 2 and args[2] is not None:
                pg = args[2]
        for k in ("key", "keyword", "wd"):
            if k in kwargs and kwargs[k] is not None:
                key = kwargs[k]
        for k in ("pg", "page"):
            if k in kwargs and kwargs[k] is not None:
                pg = kwargs[k]
        key = _clean_str(key)
        try:
            page = max(1, int(pg))
        except Exception:
            page = 1
        if not key:
            return {"list": [], "page": page, "pagecount": 1}
        data = self._api("/App/Index/findMoreVod", {
            "keywords": key, "order_val": "1", "page": str(page)})
        return {"list": self._vod_list(data), "page": page, "pagecount": 9999,
                "limit": 30}

    search = searchContent

    # -------------------- 播放 --------------------
    def _resolve(self, param, flag=""):
        raw = _clean_str(param)
        if not raw:
            return ""
        if raw.startswith("http"):
            return raw
        resolution = ""
        if "||" in raw:
            raw, tail = raw.split("||", 1)
            resolution = tail.split("@")[0]
        params = {}
        for seg in raw.split("&"):
            if "=" in seg:
                k, v = seg.split("=", 1)
                k = "vod_id" if k == "vod_d_id" else k
                params[k] = urllib.parse.unquote(v)
        if not params:
            return ""
        params.setdefault("domain_type", "8")
        params.setdefault("type", "play")
        if resolution:
            params["resolution"] = resolution
        elif flag:
            fl = _clean_str(flag)
            m = re.search(r"-(\d{3,4})$", fl)
            params["resolution"] = m.group(1) if m else fl
        data = self._api("/App/Resource/VurlDetail/showOne", params, 0)
        if not isinstance(data, dict):
            return ""
        return _clean_str(data.get("url") or data.get("play_url"))

    def _parse_pid(self, pid):
        """兼容两种 pid：新版 base64(JSON{c:[(q,param)]}) 与旧版原生 "a=b&c=d"。"""
        payload = {}
        cands = []
        raw = _clean_str(pid)
        texts = [raw]
        if not raw.startswith("{"):
            # 只有解出来确实是 JSON 对象时才当作新版 payload，
            # 否则 "e=1&q=1080" 这种原生串会被 base64 误解成 "{Z"
            try:
                decoded = base64.b64decode(raw).decode("utf-8", "ignore")
                if decoded.lstrip().startswith("{"):
                    texts.insert(0, decoded)
            except Exception:
                pass
        for text in texts:
            if not text.lstrip().startswith("{"):
                continue
            try:
                obj = json.loads(text)
            except Exception:
                continue
            if not isinstance(obj, dict) or not obj.get("c"):
                continue
            payload = obj
            for q, p in obj.get("c") or []:
                try:
                    cands.append((int(q), str(p)))
                except Exception:
                    cands.append((0, str(p)))
            break
        if not cands:
            cands = [(0, raw)]
        cands.sort(key=lambda x: -x[0])
        return payload, [(q, p) for q, p in cands if p]

    def _fetch_head(self, url, timeout=6, limit=65536):
        headers = {"User-Agent": PLAY_USER_AGENT,
                   "Referer": self.play_ref or PLAY_REFERER,
                   "Accept": "*/*"}
        r = self._raw_get(url, headers, timeout=timeout, limit=limit)
        if r is None:
            return None
        status, hdrs, body = r
        if status in (301, 302, 303, 307, 308):
            loc = (hdrs or {}).get("Location") or ""
            if loc:
                return self._fetch_head(urllib.parse.urljoin(url, loc),
                                        timeout=timeout, limit=limit)
            return None
        if status != 200:
            return None
        return body

    def _probe(self, url):
        body = self._fetch_head(url)
        if body is None:
            return None
        text = body.decode("utf-8", "ignore").lstrip("\ufeff \r\n\t")
        if text.startswith("#EXTM3U"):
            heights = [int(m.group(2)) for m in
                       re.finditer(r"RESOLUTION=(\d+)x(\d+)", text)]
            if heights:
                return {"kind": "master", "height": max(heights)}
            return {"kind": "media", "height": None}
        return {"kind": "file", "height": None}

    @staticmethod
    def _rank(q, probe):
        h = probe.get("height")
        if h is not None:
            if q >= 2160 and h < 2160:
                return 0
            if h >= 2160:
                return 3
        if q >= 2160:
            return 2
        return 1

    def _best_from(self, cands, limit=4, flag=""):
        best = None
        fallback = None
        tried = 0
        for q, param in cands:
            if tried >= limit:
                break
            tried += 1
            try:
                url = self._resolve(param, flag)
            except Exception:
                continue
            if not url:
                continue
            probe = self._probe(url)
            if probe is None:      # 探测不到（403/404/超时）交给换线
                continue
            rank = self._rank(q, probe)
            if rank <= 0:
                # 标注与实测不符（如标 4K 实为 1080）：降级可用但不优先
                if fallback is None:
                    fallback = (1, url)
                continue
            if best is None or rank > best[0]:
                best = (rank, url)
            if rank == 3:
                break
        return best or fallback

    def _switch_line(self, payload, flag):
        vid = payload.get("vid")
        if not vid:
            return None
        try:
            lines = self._lines(str(vid))
        except Exception:
            return None
        name = _sanitize(payload.get("n"))
        idx = payload.get("i")
        fl = _sanitize(flag)
        _grm = self.jiduo.get("grm") or ""
        pref = (_grm + "-") if _grm else ""
        if pref and fl.startswith(pref):
            fl = fl[len(pref):]
        for ln in lines:
            if _sanitize(ln.get("name")) == fl:
                continue
            ep = None
            if name:
                for e in ln.get("eps") or []:
                    if _sanitize(e.get("name")) == name:
                        ep = e
                        break
            if ep is None and isinstance(idx, int) and 0 <= idx < len(ln.get("eps") or []):
                ep = ln["eps"][idx]
            if not ep:
                continue
            best = self._best_from((ep.get("cands") or [])[:4], limit=4,
                                   flag=flag)
            if best:
                return best[1]
        return None

    def playerContent(self, *args, **kwargs):
        flag, pid = "", ""
        if args:
            flag = args[0] if len(args) > 0 and args[0] is not None else ""
            pid = args[1] if len(args) > 1 and args[1] is not None else ""
        if "flag" in kwargs and kwargs["flag"] is not None:
            flag = kwargs["flag"]
        if "id" in kwargs and kwargs["id"] is not None:
            pid = kwargs["id"]
        flag = _clean_str(flag)
        pid = _clean_str(pid)
        header = {"User-Agent": PLAY_USER_AGENT,
                  "Referer": self.play_ref or PLAY_REFERER}
        fail = {"parse": 0, "playUrl": "", "url": "", "header": header}
        if not pid:
            return fail
        payload, cands = self._parse_pid(pid)
        url = ""
        if cands:
            best = self._best_from(cands)
            if best:
                url = best[1]
        if not url and payload:
            url = self._switch_line(payload, flag) or ""
        if not url and cands:
            # 校验全部失败时仍交首选直链，让播放器自己尝试
            try:
                url = self._resolve(cands[0][1], flag)
            except Exception:
                url = ""
        if not url:
            return fail
        result = {"parse": 0, "playUrl": url, "url": url, "header": header,
                  "danmaku": DANMAKU_URL}
        if self.USE_HLS_PROXY and self._is_ua_protected(url):
            proxied = self._wrap_proxy(url, "m3u8")
            if proxied and proxied != url:
                result["url"] = proxied
                result["playUrl"] = proxied
        return result

    player = playerContent

    # -------------------- HLS 本地代理 --------------------
    def _injected_proxy_base(self):
        g = getattr(self, "getProxyUrl", None)
        if callable(g):
            try:
                v = (g() or "").strip()
                if v:
                    return v
            except Exception:
                pass
        for attr in ("proxyUrl", "proxy_url", "proxy"):
            v = getattr(self, attr, "")
            if isinstance(v, str) and v.strip():
                return v.strip()
        return ""

    def _probe_proxy_http(self, base):
        try:
            u = urllib.parse.urlsplit(base)
            conn = http.client.HTTPConnection(u.hostname or "127.0.0.1",
                                              u.port or 80, timeout=3)
            path = u.path or "/proxy"
            query = urllib.parse.urlencode([
                ("do", "py"), ("name", self.getName()),
                ("siteKey", self._site_key()), ("url", ""),
                ("action", "m3u8")])
            conn.request("GET", path + "?" + query,
                         headers={"User-Agent": HDR_UA})
            resp = conn.getresponse()
            resp.read(128)
            conn.close()
            return 100 <= int(resp.status) < 600
        except Exception:
            return False

    def _discover_proxy_base(self):
        for port in self._PROXY_CANDIDATE_PORTS:
            base = "http://127.0.0.1:%d/proxy" % port
            if self._probe_proxy_http(base):
                return base
        return ""

    def _proxy_base(self):
        cache = self._proxy_cache
        now = time.time()
        hit = cache.get("base")
        if hit and hit[1] > now:
            return hit[0] or ""
        resolved = ""
        injected = self._injected_proxy_base()
        if injected:
            if injected.startswith("http"):
                resolved = injected if self._probe_proxy_http(injected) else ""
            else:
                resolved = injected
        elif self.USE_HLS_PROXY:
            resolved = self._discover_proxy_base()
            if not resolved:
                resolved = self._ensure_embedded_proxy()
        ttl = self._PROXY_OK_TTL if resolved else self._PROXY_BAD_TTL
        cache["base"] = (resolved, now + ttl)
        return resolved

    def _site_key(self):
        for attr in ("siteKey", "site_key", "spiderKey", "key"):
            v = getattr(self, attr, "")
            if isinstance(v, str) and v.strip():
                return v.strip()
        return self.getName()

    def _wrap_proxy(self, url, action="ts", trust=False):
        if not url or not url.startswith("http"):
            return url or ""
        if trust:
            try:
                self._protected_hosts.add(
                    urllib.parse.urlsplit(url).netloc.lower())
            except Exception:
                pass
        base = self._proxy_base()
        if not base:
            return ""
        pair = [("url", url), ("action", action)]
        if "?" in base:
            return base + "&" + urllib.parse.urlencode(pair)
        if base.startswith("proxy://"):
            return base + "&" + urllib.parse.urlencode(pair)
        return base + "?" + urllib.parse.urlencode(
            [("do", "py"), ("name", self.getName()),
             ("siteKey", self._site_key())] + pair)

    @staticmethod
    def _proxy_params(param):
        if isinstance(param, dict):
            return {str(k): (v[0] if isinstance(v, list) and v else str(v))
                    for k, v in param.items()}
        if isinstance(param, (list, tuple)):
            param = param[0] if param else ""
        s = str(param or "").strip()
        if s.startswith("{"):
            try:
                return Spider._proxy_params(json.loads(s))
            except Exception:
                pass
        out = {}
        for p in s.split("&"):
            if "=" in p:
                k, v = p.split("=", 1)
                out.setdefault(k, urllib.parse.unquote(v))
        return out

    def _proxy_param_url(self, params):
        u = params.get("url") or ""
        if not u:
            for k in ("pic", "img", "src", "target", "href", "link",
                      "path", "uri", "u", "raw"):
                if params.get(k):
                    u = params[k]
                    break
        u = (u or "").strip().strip("\"'").strip()
        for _ in range(2):
            if "%" not in u:
                break
            try:
                u2 = urllib.parse.unquote(u)
            except Exception:
                break
            if u2 == u:
                break
            u = u2
        return u

    def _is_ua_protected(self, url):
        try:
            host = urllib.parse.urlsplit(url).netloc.lower()
        except Exception:
            return False
        if not host:
            return False
        now = time.time()
        hit = self._ua_probe_cache.get(host)
        if hit and hit[1] > now:
            return bool(hit[0])
        protected = any(host == h or host.endswith("." + h)
                        for h in self._UA_BLOCKED_HOSTS)
        if not protected:
            r = self._raw_get(url, {"User-Agent": ""}, timeout=8, limit=1024)
            if r is not None:
                protected = r[0] in (301, 302, 307, 308)
        self._ua_probe_cache[host] = (protected, now + self._UA_PROBE_TTL)
        if protected:
            self._protected_hosts.add(host)
        return protected

    def _is_proxy_allowed_host(self, host):
        if not host:
            return False
        host = host.split(":")[0]
        for h in self._protected_hosts:
            h = str(h).split(":")[0]
            if host == h or host.endswith("." + h):
                return True
        return False

    def _ensure_embedded_proxy(self):
        if self._embedded_proxy_base:
            return self._embedded_proxy_base
        with self._embedded_proxy_lock:
            if self._embedded_proxy_base:
                return self._embedded_proxy_base
            try:
                server = _HTTPServerClass(
                    (self._EMBEDDED_PROXY_HOST, 0), _EmbeddedProxyHandler)
                server.spider = self
                t = threading.Thread(target=server.serve_forever, daemon=True)
                t.start()
                port = server.server_address[1]
                self._embedded_proxy_base = "http://%s:%d/proxy" % (
                    self._EMBEDDED_PROXY_HOST, port)
                return self._embedded_proxy_base
            except Exception:
                return ""

    def _fetch_media(self, url):
        """以 Apple UA 回源；手动跟 3xx，遇到已知诱饵主机立即停。"""
        for _ in range(4):
            r = self._raw_get(url, {"User-Agent": PROXY_FETCH_UA},
                              timeout=20)
            if r is None:
                return None
            status, hdrs, body = r
            if status not in (301, 302, 307, 308):
                return r
            loc = (hdrs or {}).get("Location") or ""
            if not loc:
                return r
            host = urllib.parse.urlsplit(loc).netloc.lower()
            if any(h in host for h in self._DECOY_HOSTS):
                return r
            url = urllib.parse.urljoin(url, loc)
        return r

    _RE_TAG_URI = re.compile(r'(URI=")([^"]+)(")')

    def _rewrite_tag_uri(self, tag, base_url):
        m = self._RE_TAG_URI.search(tag)
        if not m:
            return tag
        abs_url = urllib.parse.urljoin(base_url, m.group(2))
        proxied = self._wrap_proxy(abs_url, "ts", trust=True) or abs_url
        return tag[:m.start(2)] + proxied + tag[m.end(2):]

    def _rewrite_m3u8(self, text, base_url):
        is_master = "#EXT-X-STREAM-INF" in text
        out = []
        for raw in text.replace("\r", "").split("\n"):
            line = raw.strip()
            if not line:
                continue
            if line.startswith("#"):
                out.append(self._rewrite_tag_uri(line, base_url))
                continue
            abs_url = urllib.parse.urljoin(base_url, line)
            low = line.lower()
            action = "m3u8" if (is_master or low.endswith(".m3u8")
                                or ".m3u8?" in low) else "ts"
            out.append(self._wrap_proxy(abs_url, action, trust=True) or abs_url)
        return "\n".join(out) + "\n"

    @staticmethod
    def _sniff_media(body, url, upstream_ctype=""):
        b = body or b""
        if b[:1] == b"\x47":
            return "video/mp2t"
        if b[4:8] == b"ftyp":
            return "video/mp4"
        if b[:7] == b"#EXTM3U":
            return "application/vnd.apple.mpegurl"
        up = (upstream_ctype or "").split(";")[0].strip().lower()
        if up and up not in ("text/html", "application/octet-stream"):
            return up
        low = url.lower()
        if ".ts" in low or ".m2ts" in low:
            return "video/mp2t"
        if ".mp4" in low or ".m4s" in low:
            return "video/mp4"
        return "application/octet-stream"

    def localProxy(self, *args, **kwargs):
        param = args[0] if args else kwargs.get("param", "")
        try:
            params = self._proxy_params(param)
            url = self._proxy_param_url(params)
            action = (params.get("action") or "").lower()
            if not url or not url.startswith("http"):
                return None
            if not self._is_proxy_allowed_host(
                    urllib.parse.urlsplit(url).netloc):
                return [403, "text/plain", b"", "forbidden host"]
            r = self._fetch_media(url)
            if r is None:
                return [502, "text/plain", b"", "upstream unreachable"]
            status, headers, body = r
            if status != 200:
                return [status, "text/plain", b"", "upstream %d" % status]
            low = url.lower()
            if action == "m3u8" or low.endswith(".m3u8") or ".m3u8?" in low:
                text = body.decode("utf-8", "replace")
                body = self._rewrite_m3u8(text, url).encode("utf-8")
                return [200, "application/vnd.apple.mpegurl", body]
            ctype = self._sniff_media(body, url,
                                      (headers or {}).get("Content-Type", ""))
            return [200, ctype, body]
        except Exception:
            return None


if __name__ == "__main__":
    _sp = Spider()
    print("name:", _sp.getName())
    print("home:", json.dumps(_sp.homeContent(), ensure_ascii=False)[:400])
