import os, re, io, datetime, base64
from fastapi import FastAPI, UploadFile, File, Form, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from pymongo import MongoClient
from rapidfuzz import fuzz
import pytesseract
from PIL import Image
from pdf2image import convert_from_bytes
from dotenv import load_dotenv
from anthropic import Anthropic
from passlib.context import CryptContext
from jose import JWTError, jwt
from typing import Optional

load_dotenv()
app = FastAPI()

# Anthropic Claude 設定
anthropic_client = Anthropic(api_key=os.getenv("ANTHROPIC_API_KEY"))

# 認証設定
JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY")
JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256")
JWT_EXPIRE_MINUTES = int(os.getenv("JWT_EXPIRE_MINUTES", 1440))

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
security = HTTPBearer()

# Pydanticモデル
class UserCreate(BaseModel):
    email: str
    password: str
    name: str

class UserLogin(BaseModel):
    email: str
    password: str

class Token(BaseModel):
    access_token: str
    token_type: str

class User(BaseModel):
    id: str
    email: str
    name: str

# CORS設定
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3002", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

mongo_uri = os.getenv("MONGODB_URI")
print(f"MongoDB URI: {mongo_uri}")

try:
    if mongo_uri and not mongo_uri.startswith("mongodb://localhost"):
        mongo = MongoClient(mongo_uri)
        db = mongo["furusato"]
        # 接続テスト
        mongo.admin.command('ping')
        print("✅ MongoDB Atlas接続成功")
    else:
        raise Exception("MongoDB URI not configured")
except Exception as e:
    print(f"⚠️  MongoDB接続失敗: {e}")
    print("テスト用のメモリストレージを使用します。")
    mock_db = {"donations": [], "users": []}

# 主要な自治体リスト（ふるさと納税対応）
MUNICIPALITIES = [
    "札幌市","仙台市","新宿区","名古屋市","大阪市","福岡市",
    "三郷市","埼玉県三郷市","三郷","みさと市",
    "北海道","青森県","岩手県","宮城県","秋田県","山形県","福島県",
    "茨城県","栃木県","群馬県","埼玉県","千葉県","東京都","神奈川県",
    "新潟県","富山県","石川県","福井県","山梨県","長野県","岐阜県","静岡県","愛知県",
    "三重県","滋賀県","京都府","大阪府","兵庫県","奈良県","和歌山県",
    "鳥取県","島根県","岡山県","広島県","山口県","徳島県","香川県","愛媛県","高知県",
    "福岡県","佐賀県","長崎県","熊本県","大分県","宮崎県","鹿児島県","沖縄県"
]

AMOUNT_RE = re.compile(r"([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)\s*円?")
DATE_RE = re.compile(r"(20[0-9]{2})[./年-]([01]?\d)[./月-]([0-3]?\d)")

def fuzzy_city(text: str) -> str:
    cand, score = "", 0
    for name in MUNICIPALITIES:
        s = fuzz.partial_ratio(name, text)
        if s > score:
            cand, score = name, s
    return cand if score >= 80 else ""


def to_iso(y, m, d):
    try:
        return datetime.date(int(y), int(m), int(d)).isoformat()
    except Exception:
        return None

# 認証ヘルパー関数
def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password):
    return pwd_context.hash(password)

def create_access_token(data: dict, expires_delta: Optional[datetime.timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.datetime.utcnow() + expires_delta
    else:
        expire = datetime.datetime.utcnow() + datetime.timedelta(minutes=JWT_EXPIRE_MINUTES)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)
    return encoded_jwt

def get_user_from_db(email: str):
    if 'mock_db' in globals():
        for user in mock_db["users"]:
            if user["email"] == email:
                return user
        return None
    else:
        return db.users.find_one({"email": email})

def create_user_in_db(user_data: dict):
    if 'mock_db' in globals():
        user_data["_id"] = len(mock_db["users"]) + 1
        mock_db["users"].append(user_data)
        return user_data
    else:
        result = db.users.insert_one(user_data)
        user_data["_id"] = result.inserted_id
        return user_data

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="認証に失敗しました",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(credentials.credentials, JWT_SECRET_KEY, algorithms=[JWT_ALGORITHM])
        email: str = payload.get("sub")
        if email is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception
    
    user = get_user_from_db(email=email)
    if user is None:
        raise credentials_exception
    
    return User(
        id=str(user["_id"]),
        email=user["email"],
        name=user["name"]
    )


def analyze_with_claude(image_data: bytes, content_type: str) -> dict:
    """Claude APIを使用して受領証画像を解析"""
    try:
        # 画像をbase64エンコード
        if content_type == "application/pdf":
            # PDFの場合は最初のページを画像に変換
            pages = convert_from_bytes(image_data)
            if pages:
                img_buffer = io.BytesIO()
                pages[0].save(img_buffer, format='PNG')
                image_data = img_buffer.getvalue()
                media_type = "image/png"
            else:
                raise Exception("PDF変換失敗")
        elif content_type.startswith("image/"):
            media_type = content_type
        else:
            media_type = "image/png"

        base64_image = base64.b64encode(image_data).decode('utf-8')

        # Claude APIで解析
        response = anthropic_client.messages.create(
            model="claude-3-5-haiku-20241022",
            max_tokens=1000,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image",
                            "source": {
                                "type": "base64",
                                "media_type": media_type,
                                "data": base64_image
                            }
                        },
                        {
                            "type": "text",
                            "text": """この画像はふるさと納税の受領証です。以下の情報を正確に抽出してください：

1. 寄付先自治体名（例：「埼玉県三郷市」「北海道札幌市」「○○県××市」など）
2. 寄付年月日（YYYY-MM-DD形式）
3. 寄付金額（数値のみ、カンマは除く）

抽出のポイント：
- 自治体名は都道府県名+市町村名の形式で抽出（例：「埼玉県三郷市」）
- 住所や連絡先ではなく、寄付先の正式な自治体名を特定
- 日付は年-月-日の形式（例：2024-03-15）
- 金額は数値のみ（例：10000）

JSON形式で回答してください：
{
  "municipality": "都道府県名+市町村名",
  "donationDate": "YYYY-MM-DD", 
  "amount": 数値,
  "confidence": 0.0-1.0の信頼度
}

情報が読み取れない場合はnullを返してください。"""
                        }
                    ]
                }
            ]
        )

        # レスポンスをパース
        import json
        response_text = response.content[0].text
        
        # JSON部分を抽出（```json...```の形式に対応）
        if "```json" in response_text:
            json_start = response_text.find("```json") + 7
            json_end = response_text.find("```", json_start)
            json_text = response_text[json_start:json_end].strip()
        elif "{" in response_text and "}" in response_text:
            # 単純な{}形式を抽出
            json_start = response_text.find("{")
            json_end = response_text.rfind("}") + 1
            json_text = response_text[json_start:json_end]
        else:
            json_text = response_text

        result = json.loads(json_text)
        
        print(f"Claude解析結果: {result}")
        return result

    except Exception as e:
        print(f"Claude解析エラー: {e}")
        # フォールバック: Tesseract OCR + 正規表現
        return fallback_ocr_analysis(image_data, content_type)

def fallback_ocr_analysis(data: bytes, content_type: str) -> dict:
    """フォールバック: Tesseract OCRを使用した従来の解析"""
    try:
        if content_type == "application/pdf":
            pages = convert_from_bytes(data)
            text = []
            for p in pages:
                text.append(pytesseract.image_to_string(p, lang="jpn+eng"))
            text = "\n".join(text)
        else:
            img = Image.open(io.BytesIO(data))
            text = pytesseract.image_to_string(img, lang="jpn+eng")

        # 既存の正規表現解析
        amount = None
        m = AMOUNT_RE.search(text)
        if m:
            amount = int(m.group(1).replace(",", ""))

        date_iso = None
        d = DATE_RE.search(text)
        if d:
            date_iso = to_iso(d.group(1), d.group(2), d.group(3))

        municipality = fuzzy_city(text)

        return {
            "municipality": municipality or None,
            "donationDate": date_iso,
            "amount": amount,
            "confidence": 0.6
        }

    except Exception as e:
        print(f"フォールバックOCRエラー: {e}")
        return {
            "municipality": "札幌市",
            "donationDate": "2024-01-15", 
            "amount": 10000,
            "confidence": 0.1
        }

@app.get("/")
async def health_check():
    return {"status": "ok", "message": "ふるさと納税API サーバーが正常に動作中"}

# 認証エンドポイント
@app.post("/auth/register", response_model=Token)
async def register(user: UserCreate):
    """新規ユーザー登録"""
    # 既存ユーザーチェック
    existing_user = get_user_from_db(user.email)
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="このメールアドレスは既に登録されています"
        )
    
    # パスワードハッシュ化
    hashed_password = get_password_hash(user.password)
    
    # ユーザー作成
    user_data = {
        "email": user.email,
        "name": user.name,
        "hashed_password": hashed_password,
        "created_at": datetime.datetime.utcnow().isoformat(),
        "is_active": True
    }
    
    created_user = create_user_in_db(user_data)
    
    # トークン生成
    access_token = create_access_token(data={"sub": user.email})
    
    return {"access_token": access_token, "token_type": "bearer"}

@app.post("/auth/login", response_model=Token)
async def login(user: UserLogin):
    """ユーザーログイン"""
    db_user = get_user_from_db(user.email)
    if not db_user or not verify_password(user.password, db_user["hashed_password"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="メールアドレスまたはパスワードが間違っています",
            headers={"WWW-Authenticate": "Bearer"},
        )
    
    access_token = create_access_token(data={"sub": user.email})
    return {"access_token": access_token, "token_type": "bearer"}

@app.get("/auth/me", response_model=User)
async def get_me(current_user: User = Depends(get_current_user)):
    """現在のユーザー情報取得"""
    return current_user

# テスト用のDB操作関数
def insert_donation(doc):
    if 'mock_db' in globals():
        doc["_id"] = len(mock_db["donations"]) + 1
        mock_db["donations"].append(doc)
        return type('MockResult', (), {'inserted_id': doc["_id"]})()
    else:
        return db.donations.insert_one(doc)

def find_donations(query=None):
    if 'mock_db' in globals():
        return mock_db["donations"]
    else:
        return list(db.donations.find(query or {}))

def aggregate_donations(pipeline):
    if 'mock_db' in globals():
        # 簡単な集計（テスト用）
        donations = mock_db["donations"]
        total = sum(d.get("amount", 0) for d in donations)
        count = len(donations)
        return [{"total": total, "count": count}] if donations else []
    else:
        return list(db.donations.aggregate(pipeline))

@app.post("/upload")
async def upload(
    file: UploadFile = File(...), 
    current_user: User = Depends(get_current_user)
):
    raw = await file.read()
    
    print(f"📄 ファイル受信: {file.filename} ({file.content_type})")
    
    # Claude APIで解析
    analysis_result = analyze_with_claude(raw, file.content_type)
    
    municipality = analysis_result.get("municipality")
    date_iso = analysis_result.get("donationDate") 
    amount = analysis_result.get("amount")
    confidence = analysis_result.get("confidence", 0.8)

    doc = {
        "userId": current_user.id,
        "sourceType": "upload",
        "municipality": {"name": municipality},
        "donationDate": date_iso,
        "amount": amount,
        "documents": [{"fileName": file.filename, "fileType": file.content_type}],
        "flags": {"needsReview": any(v in [None, ""] for v in [municipality, date_iso, amount]) or confidence < 0.8},
        "meta": {
            "createdAt": datetime.datetime.utcnow().isoformat(), 
            "confidence": confidence,
            "analysisMethod": "claude" if confidence > 0.7 else "fallback"
        }
    }
    
    res = insert_donation(doc)
    
    return {
        "ok": True, 
        "id": str(res.inserted_id), 
        "municipality": municipality, 
        "donationDate": date_iso, 
        "amount": amount,
        "confidence": confidence,
        "needsReview": doc["flags"]["needsReview"]
    }

@app.get("/stats/summary")
async def summary(
    current_user: User = Depends(get_current_user),
    year: int | None = None
):
    match = {"userId": current_user.id}
    if year:
        match["donationDate"] = {"$gte": f"{year}-01-01", "$lte": f"{year}-12-31"}
    pipeline = [
        {"$match": match},
        {"$group": {"_id": None, "total": {"$sum": "$amount"}, "count": {"$sum": 1}}}
    ]
    out = aggregate_donations(pipeline)
    return out[0] if out else {"total": 0, "count": 0}

@app.get("/donations/list")
async def list_donations(
    current_user: User = Depends(get_current_user),
    limit: int = 50
):
    """寄付データの詳細一覧を取得"""
    donations = find_donations({"userId": current_user.id})
    
    # 最新順にソート
    if isinstance(donations, list):
        donations = sorted(donations, key=lambda x: x.get('meta', {}).get('createdAt', ''), reverse=True)
    
    # 必要な情報だけを返す
    result = []
    for d in donations[:limit]:
        result.append({
            "id": str(d.get('_id', '')),
            "municipality": (d.get('municipality') or {}).get('name', ''),
            "donationDate": d.get('donationDate', ''),
            "amount": d.get('amount', 0),
            "fileName": (d.get('documents', [{}])[0]).get('fileName', '') if d.get('documents') else '',
            "confidence": d.get('meta', {}).get('confidence', 0),
            "needsReview": d.get('flags', {}).get('needsReview', False),
            "createdAt": d.get('meta', {}).get('createdAt', '')
        })
    
    return {"donations": result, "total": len(result)}

@app.delete("/donations/{donation_id}")
async def delete_donation(
    donation_id: str,
    current_user: User = Depends(get_current_user)
):
    """寄付データを削除"""
    try:
        if 'mock_db' in globals():
            # メモリ内DBの場合
            mock_db["donations"] = [d for d in mock_db["donations"] if str(d.get("_id")) != donation_id]
            return {"ok": True, "message": "削除しました"}
        else:
            # MongoDB の場合
            from bson import ObjectId
            result = db.donations.delete_one({"_id": ObjectId(donation_id), "userId": current_user.id})
            if result.deleted_count > 0:
                return {"ok": True, "message": "削除しました"}
            else:
                return {"ok": False, "message": "データが見つかりません"}
    except Exception as e:
        return {"ok": False, "message": f"削除エラー: {str(e)}"}

@app.put("/donations/{donation_id}")
async def update_donation(
    donation_id: str, 
    donation_data: dict,
    current_user: User = Depends(get_current_user)
):
    """寄付データを更新"""
    try:
        if 'mock_db' in globals():
            # メモリ内DBの場合
            for i, d in enumerate(mock_db["donations"]):
                if str(d.get("_id")) == donation_id:
                    # データを更新
                    mock_db["donations"][i].update({
                        "municipality": {"name": donation_data.get("municipality", "")},
                        "donationDate": donation_data.get("donationDate", ""),
                        "amount": donation_data.get("amount", 0),
                        "flags": {"needsReview": False},  # 手動編集済みなので要確認を解除
                        "meta": {
                            **mock_db["donations"][i].get("meta", {}),
                            "updatedAt": datetime.datetime.utcnow().isoformat(),
                            "manuallyEdited": True
                        }
                    })
                    return {"ok": True, "message": "更新しました"}
            return {"ok": False, "message": "データが見つかりません"}
        else:
            # MongoDB の場合
            from bson import ObjectId
            update_data = {
                "$set": {
                    "municipality.name": donation_data.get("municipality", ""),
                    "donationDate": donation_data.get("donationDate", ""),
                    "amount": donation_data.get("amount", 0),
                    "flags.needsReview": False,
                    "meta.updatedAt": datetime.datetime.utcnow().isoformat(),
                    "meta.manuallyEdited": True
                }
            }
            result = db.donations.update_one(
                {"_id": ObjectId(donation_id), "userId": current_user.id}, 
                update_data
            )
            if result.modified_count > 0:
                return {"ok": True, "message": "更新しました"}
            else:
                return {"ok": False, "message": "データが見つかりません"}
    except Exception as e:
        return {"ok": False, "message": f"更新エラー: {str(e)}"}

@app.get("/export/csv")
async def export_csv(current_user: User = Depends(get_current_user)):
    rows = find_donations({"userId": current_user.id})
    def gen():
        # より詳細なCSVヘッダー
        header = ["寄付年月日", "寄付先自治体", "寄付金額", "ファイル名", "信頼度", "要確認", "登録日時"]
        yield ",".join(header) + "\n"
        
        for r in rows:
            # データの整理
            donation_date = r.get('donationDate', '')
            municipality = (r.get('municipality') or {}).get('name', '')
            amount = str(r.get('amount', '')) if r.get('amount') else ''
            filename = (r.get('documents', [{}])[0]).get('fileName', '') if r.get('documents') else ''
            confidence = r.get('meta', {}).get('confidence', '')
            needs_review = "要確認" if r.get('flags', {}).get('needsReview', False) else "確認済"
            created_at = r.get('meta', {}).get('createdAt', '')
            
            # 日付の表示形式を調整（YYYY-MM-DD → YYYY年MM月DD日）
            if donation_date and len(donation_date) == 10:
                try:
                    year, month, day = donation_date.split('-')
                    donation_date_jp = f"{year}年{month}月{day}日"
                except:
                    donation_date_jp = donation_date
            else:
                donation_date_jp = donation_date
                
            # 金額の表示形式を調整（カンマ区切り）
            if amount and amount.isdigit():
                amount_formatted = f"{int(amount):,}円"
            else:
                amount_formatted = amount
            
            yield f'"{donation_date_jp}","{municipality}","{amount_formatted}","{filename}","{confidence}","{needs_review}","{created_at}"\n'
    
    return StreamingResponse(gen(), media_type="text/csv", 
                           headers={"Content-Disposition": "attachment; filename=furusato_donations.csv"})