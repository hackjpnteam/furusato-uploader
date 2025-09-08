# ふるさと納税レシート／受領証 画像アップロード集計ツール（MVP）

日本のふるさと納税（地方自治体への寄付）の受領証を画像・PDF形式でアップロードし、AI（Claude API）を活用して自動的に寄付情報を抽出・集計するWebアプリケーションです。

## 🎯 主な機能

- **📤 画像・PDF アップロード**: 受領証の画像やPDFファイルを簡単にアップロード
- **🤖 AI自動解析**: Claude APIを使用した高精度な文字認識・データ抽出
- **📊 ダッシュボード**: 寄付データの一覧表示、編集・削除機能
- **📈 集計機能**: 年度別の寄付合計金額・件数を自動計算
- **📋 CSV出力**: 確定申告用のCSVファイルダウンロード
- **🔐 ユーザー認証**: JWT認証による安全なデータ管理

## 🛠️ 技術スタック

### フロントエンド
- **Next.js 14+** (App Router)
- **TypeScript**
- **Tailwind CSS**
- **shadcn/ui** コンポーネント

### バックエンド  
- **FastAPI** (Python)
- **MongoDB Atlas** (クラウドデータベース)
- **JWT認証** (bcrypt + jose)

### AI・OCR
- **Claude API** (Anthropic) - メイン解析
- **Tesseract OCR** - フォールバック

## 🚀 セットアップ

### 必要な環境
- Node.js 18+
- Python 3.9+
- MongoDB Atlas アカウント
- Anthropic API キー

### 1. リポジトリのクローン
```bash
git clone https://github.com/hackjpnteam/furusato.git
cd furusato
```

### 2. 環境変数の設定
`.env.example`を参考に`.env`ファイルを作成し、以下の値を設定：

```env
MONGODB_URI=mongodb+srv://username:password@cluster.mongodb.net/
NEXT_PUBLIC_API_BASE=http://localhost:8000
ANTHROPIC_API_KEY=sk-ant-api03-your-key-here
JWT_SECRET_KEY=your-very-secure-random-secret-key
```

### 3. バックエンドの起動
```bash
# Python仮想環境の作成（初回のみ）
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\\Scripts\\activate

# 依存関係のインストール
cd api
pip install fastapi uvicorn python-multipart pillow pytesseract pdf2image python-dotenv anthropic pymongo rapidfuzz passlib python-jose bcrypt

# サーバー起動
python -m uvicorn app.main:app --reload --port 8000
```

### 4. フロントエンドの起動
```bash
# 新しいターミナルで
cd web
npm install
npm run dev
```

アプリケーションは `http://localhost:3000` で利用できます。

## 📱 使い方

### 1. ユーザー登録・ログイン
- 初回利用時はユーザー登録を行います
- メールアドレスとパスワードでログイン

### 2. 受領証のアップロード
- 「アップロード」ページで受領証の画像・PDFを選択
- 複数ファイルの同時アップロードに対応
- AI自動解析により以下の情報を抽出：
  - 寄付先自治体名
  - 寄付年月日  
  - 寄付金額

### 3. データの確認・編集
- ダッシュボードで解析結果を確認
- 必要に応じてデータの手動編集・削除が可能
- 信頼度が低い場合は「要確認」マークで表示

### 4. CSV出力
- ダッシュボードから「CSVダウンロード」ボタンクリック
- 確定申告に必要な形式で出力

## 🏗️ アーキテクチャ

```
┌─────────────────┐    ┌──────────────────┐    ┌─────────────────┐
│   Next.js       │    │   FastAPI        │    │   MongoDB       │
│   (Frontend)    │◄──►│   (Backend API)  │◄──►│   Atlas         │
│                 │    │                  │    │                 │
│ - UI Components │    │ - OCR Processing │    │ - User Data     │
│ - Auth Context  │    │ - JWT Auth       │    │ - Donation Data │
│ - API Calls     │    │ - File Upload    │    │                 │
└─────────────────┘    └──────────────────┘    └─────────────────┘
                                ↓
                       ┌──────────────────┐
                       │   Claude API     │
                       │   (Anthropic)    │
                       │                  │
                       │ - Image Analysis │
                       │ - Text Extract   │
                       └──────────────────┘
```

## 🔧 API エンドポイント

### 認証
- `POST /auth/register` - ユーザー登録
- `POST /auth/login` - ログイン
- `GET /auth/me` - ユーザー情報取得

### データ管理
- `POST /upload` - ファイルアップロード・解析
- `GET /donations/list` - 寄付データ一覧
- `PUT /donations/{id}` - データ更新
- `DELETE /donations/{id}` - データ削除
- `GET /stats/summary` - 集計情報
- `GET /export/csv` - CSV出力

## 🌟 特徴

### AI自動解析
- Claude APIによる高精度な日本語文字認識
- 自治体名、日付、金額の自動抽出
- フォールバックとしてTesseract OCRも搭載

### ユーザーフレンドリー
- 直感的なドラッグ&ドロップUI
- レスポンシブデザイン（PC・スマホ対応）
- 信頼度表示による品質管理

### セキュリティ
- JWT認証による安全なデータアクセス
- パスワードのbcryptハッシュ化
- ユーザーごとのデータ分離

## 📄 ライセンス

このプロジェクトはMITライセンスの下で公開されています。

## 🤝 コントリビューション

プルリクエストやイシューの報告を歓迎します。

## ⚠️ 注意事項

- Anthropic API キーが必要です
- 本ツールはMVP（最小実行可能プロダクト）版です
- 確定申告前には必ずデータの最終確認を行ってください