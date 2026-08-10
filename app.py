import requests
import json
import os
import time
import threading
from datetime import datetime, timedelta
import pytz
import asyncio
from flask import Flask, request, jsonify
from flask_cors import CORS
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
from google.protobuf.json_format import MessageToJson
import binascii
import aiohttp
import warnings
from dotenv import load_dotenv
from concurrent.futures import ThreadPoolExecutor
from urllib3.exceptions import InsecureRequestWarning

# Import các file pb2
try:
    import like_pb2
    import like_count_pb2
    import uid_generator_pb2
    import my_pb2
    import output_pb2
except ImportError:
    print("⚠️ Cảnh báo: Không tìm thấy một số module pb2")

# Load environment variables
load_dotenv()

# ===================== PHẦN API =====================
app = Flask(__name__)
CORS(app)
warnings.filterwarnings("ignore", category=InsecureRequestWarning)

# Environment variables
API_TOKEN = os.getenv('TELEGRAM_BOT_TOKEN', '')
LIKES_API_KEY = os.getenv('LIKES_API_KEY', 'oggydz')
DEFAULT_REGION = os.getenv('DEFAULT_REGION', 'BD')
AES_KEY = os.getenv('AES_KEY', b'Yg&tc%DEuh6%Zc^8').encode() if isinstance(os.getenv('AES_KEY', 'Yg&tc%DEuh6%Zc^8'), str) else os.getenv('AES_KEY', b'Yg&tc%DEuh6%Zc^8')
AES_IV = os.getenv('AES_IV', b'6oyZDr22E3ychjM%').encode() if isinstance(os.getenv('AES_IV', '6oyZDr22E3ychjM%'), str) else os.getenv('AES_IV', b'6oyZDr22E3ychjM%')

# Ensure key and IV are bytes and correct length
if isinstance(AES_KEY, str):
    AES_KEY = AES_KEY.encode()
if isinstance(AES_IV, str):
    AES_IV = AES_IV.encode()

# Pad keys to correct length if needed
if len(AES_KEY) < 16:
    AES_KEY = (AES_KEY * 2)[:16]
if len(AES_IV) < 16:
    AES_IV = (AES_IV * 2)[:16]

TOKEN_FILE = "token_bd.json"
ACC_FILE = "acc.json"
TOKEN_REFRESH_INTERVAL = 8 * 60 * 60
REGION = DEFAULT_REGION
_executor = ThreadPoolExecutor(max_workers=100)

# ===================== GIỚI HẠN LƯỢT LIKE =====================
DAILY_LIKE_LIMIT_FILE = "daily_limit.json"
LIKE_USAGE_FILE = "like_usage.json"

def load_daily_limit():
    if os.path.exists(DAILY_LIKE_LIMIT_FILE):
        try:
            with open(DAILY_LIKE_LIMIT_FILE, 'r') as f:
                data = json.load(f)
                return data.get('limit', 4)
        except:
            return 4
    return 4

def save_daily_limit(limit):
    with open(DAILY_LIKE_LIMIT_FILE, 'w') as f:
        json.dump({'limit': limit}, f, indent=4)

DAILY_LIKE_LIMIT = load_daily_limit()

def load_like_usage():
    if os.path.exists(LIKE_USAGE_FILE):
        try:
            with open(LIKE_USAGE_FILE, 'r') as f:
                return json.load(f)
        except:
            return {"date": datetime.now(pytz.timezone('Asia/Ho_Chi_Minh')).strftime("%Y-%m-%d"), "count": 0}
    return {"date": datetime.now(pytz.timezone('Asia/Ho_Chi_Minh')).strftime("%Y-%m-%d"), "count": 0}

def save_like_usage(usage):
    with open(LIKE_USAGE_FILE, 'w') as f:
        json.dump(usage, f, indent=4)

def check_and_increment_like_usage(is_admin=False):
    """
    Kiểm tra và tăng lượt sử dụng like.
    """
    if is_admin:
        return True, 999, 0
    
    global DAILY_LIKE_LIMIT
    DAILY_LIKE_LIMIT = load_daily_limit()
    
    usage = load_like_usage()
    vn_tz = pytz.timezone('Asia/Ho_Chi_Minh')
    today = datetime.now(vn_tz).strftime("%Y-%m-%d")
    
    if usage["date"] != today:
        usage = {"date": today, "count": 0}
        save_like_usage(usage)
    
    total_used = usage["count"]
    
    if total_used >= DAILY_LIKE_LIMIT:
        return False, 0, total_used
    
    usage["count"] = total_used + 1
    save_like_usage(usage)
    remaining = DAILY_LIKE_LIMIT - usage["count"]
    return True, remaining, usage["count"]

def get_daily_usage_info():
    global DAILY_LIKE_LIMIT
    DAILY_LIKE_LIMIT = load_daily_limit()
    
    usage = load_like_usage()
    vn_tz = pytz.timezone('Asia/Ho_Chi_Minh')
    today = datetime.now(vn_tz).strftime("%Y-%m-%d")
    
    if usage["date"] != today:
        return {
            "used": 0,
            "remaining": DAILY_LIKE_LIMIT,
            "total": DAILY_LIKE_LIMIT,
            "date": today
        }
    
    return {
        "used": usage["count"],
        "remaining": max(0, DAILY_LIKE_LIMIT - usage["count"]),
        "total": DAILY_LIKE_LIMIT,
        "date": usage["date"]
    }

# ===================== ENCRYPTION =====================
def enc(uid):
    """Mã hóa UID"""
    try:
        msg = uid_generator_pb2.PlayersPersonal()
        msg.playerid = int(uid)
        message = msg.SerializeToString()
        cipher = AES.new(AES_KEY[:16], AES.MODE_CBC, AES_IV[:16])
        encrypted = cipher.encrypt(pad(message, 16))
        return binascii.hexlify(encrypted).decode()
    except Exception as e:
        print(f"❌ Lỗi mã hóa: {e}")
        return ""

def decrypt_message(encrypted_hex):
    """Giải mã thông điệp"""
    try:
        encrypted = bytes.fromhex(encrypted_hex)
        cipher = AES.new(AES_KEY[:16], AES.MODE_CBC, AES_IV[:16])
        decrypted = cipher.decrypt(encrypted)
        return decrypted
    except Exception as e:
        print(f"❌ Lỗi giải mã: {e}")
        return None

def encrypt_message(message):
    """Mã hóa thông điệp"""
    try:
        cipher = AES.new(AES_KEY[:16], AES.MODE_CBC, AES_IV[:16])
        encrypted = cipher.encrypt(pad(message, 16))
        return binascii.hexlify(encrypted).decode()
    except Exception as e:
        print(f"❌ Lỗi mã hóa: {e}")
        return ""

# ===================== LOAD TOKENS =====================
def _load_token_file():
    try:
        if os.path.exists(TOKEN_FILE):
            with open(TOKEN_FILE, 'r') as f:
                data = json.load(f)
                created_at = data.get('created_at', 0.0)
                tokens = data.get('tokens', [])
                return created_at, tokens
    except Exception as e:
        print(f"❌ Lỗi đọc {TOKEN_FILE}: {e}")
    return 0.0, []

def _save_token_file(token_list):
    try:
        data = {
            'created_at': time.time(),
            'tokens': token_list
        }
        with open(TOKEN_FILE, 'w') as f:
            json.dump(data, f, indent=4)
    except Exception as e:
        print(f"❌ Lỗi lưu {TOKEN_FILE}: {e}")

TOKEN_POOL = {}

def ensure_tokens_valid():
    """Tải token nếu còn hạn"""
    try:
        _, token_list = _load_token_file()
        if token_list:
            TOKEN_POOL[REGION] = {
                "all_tokens": [t.get("token", t) if isinstance(t, dict) else t for t in token_list],
                "current_index": 0,
                "total_tokens": len(token_list)
            }
            print(f"✅ Đã tải {len(token_list)} tokens")
    except:
        print("⚠️ Không tìm thấy tokens")

def get_next_token():
    """Lấy token tiếp theo từ pool"""
    if REGION not in TOKEN_POOL or TOKEN_POOL[REGION].get("total_tokens", 0) == 0:
        ensure_tokens_valid()
    
    pool = TOKEN_POOL.get(REGION, {})
    total = pool.get("total_tokens", 0)
    if total == 0:
        return ""
    
    idx = pool["current_index"]
    token = pool["all_tokens"][idx]
    pool["current_index"] = (idx + 1) % total
    return token

# ===================== REQUEST FUNCTIONS =====================
async def send_request(session, edata, token, url, headers):
    try:
        async with session.post(url, data=edata, headers={**headers, 'Authorization': f"Bearer {token}"}) as r:
            return await r.text()
    except:
        return None

async def send_multiple_requests(uid, server_name, url):
    """Gửi multiple request để like"""
    msg = like_pb2.like()
    msg.uid = int(uid)
    msg.region = server_name
    encrypted = encrypt_message(msg.SerializeToString())
    edata = bytes.fromhex(encrypted)
    tokens = []
    
    pool = TOKEN_POOL.get(REGION, {})
    if pool.get("all_tokens"):
        tokens = pool["all_tokens"]
    
    if not tokens:
        return []
    
    headers = {
        'User-Agent': "Dalvik/2.1.0 (Linux; U; Android 9; ASUS_Z01QD Build/PI)",
        'Connection': "Keep-Alive",
        'Accept-Encoding': "gzip",
        'Content-Type': "application/x-www-form-urlencoded",
        'Expect': "100-continue",
        'X-Unity-Version': "2018.4.11f1",
        'X-GA': "v1 1",
        'ReleaseVersion': "OB54"
    }
    
    async with aiohttp.ClientSession() as session:
        tasks = [
            send_request(session, edata, tokens[i % len(tokens)], url, headers)
            for i in range(200)
        ]
        return await asyncio.gather(*tasks, return_exceptions=True)

def make_request(encrypt, server_name, token):
    """Gửi request để lấy thông tin player"""
    url = (
        "https://client.ind.freefiremobile.com/GetPlayerPersonalShow" if server_name == "IND"
        else "https://client.us.freefiremobile.com/GetPlayerPersonalShow" if server_name in {"BR","US","SAC","NA"}
        else "https://clientbp.ggpolarbear.com/GetPlayerPersonalShow"
    )
    headers = {
        'User-Agent': "Dalvik/2.1.0 (Linux; U; Android 9; ASUS_Z01QD Build/PI)",
        'Connection': "Keep-Alive",
        'Accept-Encoding': "gzip",
        'Authorization': f"Bearer {token}",
        'Content-Type': "application/x-www-form-urlencoded",
        'Expect': "100-continue",
        'X-Unity-Version': "2018.4.11f1",
        'X-GA': "v1 1",
        'ReleaseVersion': "OB54"
    }
    try:
        r = requests.post(url, data=bytes.fromhex(encrypt), headers=headers, verify=False, timeout=10)
        if r.status_code != 200:
            return None
        items = like_count_pb2.Info()
        items.ParseFromString(r.content)
        return items
    except:
        return None

# ===================== ROUTES API =====================
@app.route('/like', methods=['GET'])
def handle_like_request():
    """Endpoint gốc: /like?uid=xxx&region=xxx"""
    uid = request.args.get("uid")
    region = request.args.get("region", DEFAULT_REGION).upper()
    is_admin = request.args.get("admin", "false").lower() == "true"
    
    if not uid or not region:
        return jsonify({"error": "UID and region are required"}), 400

    # Kiểm tra giới hạn lượt sử dụng
    allowed, remaining, total_used = check_and_increment_like_usage(is_admin)
    if not allowed:
        return jsonify({
            "error": "daily_limit_exceeded",
            "message": f"🔁 Lượt Sử Dụng Hôm Nay Đã Hết!\n\nGiới hạn: {DAILY_LIKE_LIMIT} lần/ngày\nVui lòng thử lại lúc 00:00h",
            "used": total_used,
            "limit": DAILY_LIKE_LIMIT,
            "remaining": 0
        }), 429

    try:
        token = get_next_token()
        if not token:
            return jsonify({"error": "Không có token khả dụng"}), 500

        encrypted_uid = enc(uid)
        if not encrypted_uid:
            return jsonify({"error": "Lỗi mã hóa UID"}), 500

        before = make_request(encrypted_uid, region, token)
        if not before:
            return jsonify({"error": "Failed to retrieve player info"}), 500
        
        before_data = json.loads(MessageToJson(before))
        before_like = int(before_data.get('AccountInfo', {}).get('Likes', 0))

        url = (
            "https://client.ind.freefiremobile.com/LikeProfile" if region == "IND"
            else "https://client.us.freefiremobile.com/LikeProfile" if region in {"BR","US","SAC","NA"}
            else "https://clientbp.ggpolarbear.com/LikeProfile"
        )
        
        asyncio.run(send_multiple_requests(uid, region, url))

        after = make_request(encrypted_uid, region, token)
        if not after:
            return jsonify({"error": "Failed to retrieve player info after likes"}), 500
        
        after_data = json.loads(MessageToJson(after))
        after_like = int(after_data.get('AccountInfo', {}).get('Likes', 0))
        like_given = after_like - before_like

        usage_info = get_daily_usage_info()

        return jsonify({
            "added": like_given,
            "after": after_like,
            "before": before_like,
            "nickname": after_data.get('AccountInfo', {}).get('PlayerNickname', ''),
            "uid": after_data.get('AccountInfo', {}).get('UID', 0),
            "status": 1 if like_given != 0 else 2,
            "daily_usage": {
                "used": usage_info["used"] if not is_admin else 0,
                "remaining": usage_info["remaining"] if not is_admin else 999,
                "limit": DAILY_LIKE_LIMIT if not is_admin else "Không giới hạn"
            }
        })
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/likes', methods=['GET'])
def handle_likes_request():
    """Endpoint mới: /likes?uid=xxx&key=oggydz"""
    uid = request.args.get("uid")
    key = request.args.get("key")
    region = request.args.get("region", DEFAULT_REGION).upper()
    
    # Kiểm tra key
    if key != LIKES_API_KEY:
        return jsonify({
            "error": "invalid_key",
            "message": "API key không hợp lệ"
        }), 401
    
    if not uid:
        return jsonify({"error": "UID is required"}), 400

    # Kiểm tra giới hạn lượt sử dụng
    allowed, remaining, total_used = check_and_increment_like_usage(is_admin=False)
    if not allowed:
        return jsonify({
            "error": "daily_limit_exceeded",
            "message": f"🔁 Lượt Sử Dụng Hôm Nay Đã Hết!\n\nGiới hạn: {DAILY_LIKE_LIMIT} lần/ngày",
            "used": total_used,
            "limit": DAILY_LIKE_LIMIT,
            "remaining": 0
        }), 429

    try:
        token = get_next_token()
        if not token:
            return jsonify({"error": "Không có token khả dụng"}), 500

        encrypted_uid = enc(uid)
        if not encrypted_uid:
            return jsonify({"error": "Lỗi mã hóa UID"}), 500

        before = make_request(encrypted_uid, region, token)
        if not before:
            return jsonify({"error": "Failed to retrieve player info"}), 500
        
        before_data = json.loads(MessageToJson(before))
        before_like = int(before_data.get('AccountInfo', {}).get('Likes', 0))

        url = (
            "https://client.ind.freefiremobile.com/LikeProfile" if region == "IND"
            else "https://client.us.freefiremobile.com/LikeProfile" if region in {"BR","US","SAC","NA"}
            else "https://clientbp.ggpolarbear.com/LikeProfile"
        )
        
        asyncio.run(send_multiple_requests(uid, region, url))

        after = make_request(encrypted_uid, region, token)
        if not after:
            return jsonify({"error": "Failed to retrieve player info after likes"}), 500
        
        after_data = json.loads(MessageToJson(after))
        after_like = int(after_data.get('AccountInfo', {}).get('Likes', 0))
        like_given = after_like - before_like

        usage_info = get_daily_usage_info()

        return jsonify({
            "success": True,
            "added": like_given,
            "after": after_like,
            "before": before_like,
            "nickname": after_data.get('AccountInfo', {}).get('PlayerNickname', ''),
            "uid": after_data.get('AccountInfo', {}).get('UID', 0),
            "status": 1 if like_given != 0 else 2,
            "daily_usage": usage_info
        })
    except Exception as e:
        return jsonify({"error": str(e), "success": False}), 500

@app.route('/health', methods=['GET'])
def health_check():
    """Health check endpoint"""
    usage = get_daily_usage_info()
    return jsonify({
        "status": "ok",
        "region": REGION,
        "api_version": "1.0",
        "daily_usage": usage
    }), 200

@app.route('/daily-usage', methods=['GET'])
def get_daily_usage():
    """Lấy thông tin sử dụng hàng ngày"""
    info = get_daily_usage_info()
    return jsonify({
        "date": info["date"],
        "used": info["used"],
        "remaining": info["remaining"],
        "limit": DAILY_LIKE_LIMIT,
        "is_exceeded": info["remaining"] <= 0
    })

@app.route('/token-status', methods=['GET'])
def route_token_status():
    """Kiểm tra trạng thái token"""
    created_at, token_list = _load_token_file()
    elapsed = time.time() - created_at if created_at else 0
    remaining = max(0, TOKEN_REFRESH_INTERVAL - elapsed)
    return jsonify({
        "total_tokens": len(token_list),
        "expired": elapsed >= TOKEN_REFRESH_INTERVAL,
        "remaining_minutes": int(remaining // 60),
    })

@app.route('/', methods=['GET'])
def index():
    """Welcome endpoint"""
    return jsonify({
        "message": "🎮 Welcome to Free Fire Likes API",
        "endpoints": {
            "/like": "GET - Legacy endpoint (requires uid, region, optional: admin)",
            "/likes": "GET - New endpoint (requires uid, key, optional: region)",
            "/health": "GET - Health check",
            "/daily-usage": "GET - Daily usage info",
            "/token-status": "GET - Token status"
        },
        "example": "https://botlikes.onrender.com/likes?uid=123456789&key=oggydz",
        "version": "1.0"
    })

@app.errorhandler(404)
def not_found(error):
    return jsonify({"error": "Endpoint not found"}), 404

@app.errorhandler(500)
def server_error(error):
    return jsonify({"error": "Internal server error"}), 500

if __name__ == '__main__':
    port = int(os.getenv('PORT', 3331))
    print(f"🚀 Khởi động API server trên port {port}...")
    ensure_tokens_valid()
    app.run(host='0.0.0.0', port=port, debug=False)
