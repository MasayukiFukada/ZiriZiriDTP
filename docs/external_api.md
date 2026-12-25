# 外部アプリ連携 API ガイド (External Print API)

ZiriZiriDTP をローカル稼働の汎用ミニ印刷ハブとして利用し、Beat46 をはじめとする外部 Web アプリやスクリプトから感熱レシートをプレビュー・印刷するための API 仕様です。

---

## 1. CORS 設定

デフォルトで、以下のローカル / LAN プライベート IP オリジンからのブラウザ直接 `fetch` を許可しています。

- `http(s)://localhost(:PORT)`
- `http(s)://127.0.0.1(:PORT)` / `[::1](:PORT)`
- `http(s)://10.x.x.x(:PORT)` / `172.16-31.x.x(:PORT)` / `192.168.x.x(:PORT)`

環境変数でカスタマイズできます。

| 環境変数 | 内容 |
| :--- | :--- |
| `ZIRIZIRI_CORS_ORIGINS` | 許可するオリジンをカンマ区切りで明示指定（例: `http://localhost:5173,http://localhost:3000`）。指定時は正規表現を無効化します。 |
| `ZIRIZIRI_CORS_ORIGIN_REGEX` | `ZIRIZIRI_CORS_ORIGINS` が未指定の場合に使用する許可オリジン正規表現。 |

※ 認証情報は使用しない構成（`allow_credentials=False`）で、許可メソッドは `GET`, `POST`, `OPTIONS` です。

---

## 2. 2段階ヘルスチェック (`GET /api/health`)

既存の `GET /api/status` は呼び出すたびに BLE スキャン・接続を行うため、外部アプリの画面表示時の判定には `GET /api/health` の利用を推奨します。

### 高速チェック（BLE 非接触・即レス）
```http
GET /api/health
```
```json
{
  "status": "ok",
  "busy": false,
  "printable": true,
  "printer": {
    "name": "SWS-PT1",
    "mac": "AA:BB:CC:DE:04:EF",
    "checked": false,
    "connected": null,
    "last_battery": 85,
    "paper_out": false,
    "overheat": false
  },
  "capabilities": ["document", "text", "todo", "route", "wifi", "image", "test"]
}
```
- `busy`: プリンタ排他ロック（`asyncio.Lock`）が占有中かどうか。
- `printable`: 高速チェック時は `not busy`。

### 実機疎通チェック（印刷直前・接続確認ボタン向け）
```http
GET /api/health?check_printer=true
```
- `driver.get_status()` を実行して実機の接続可否・バッテリー残量・用紙切れ・過熱状態を確認します。
- `printable` は `connected && !paper_out && !overheat` で判定されます。
- 接続できない場合は `printer.error` に理由が含まれます。

---

## 3. 汎用ドキュメント API

特定アプリのドメイン知識を持たない汎用ブロック配列を受け取り、384px 幅（58mm 感熱紙）・1-bit・偶数ラインの画像に組版します。

| エンドポイント | 説明 |
| :--- | :--- |
| `POST /api/preview/document` | プレビュー画像を返却（`{ preview, height, estimated_mm }`） |
| `POST /api/print/document` | レンダリングして実印刷（`{ status, chunks, battery }` / 通信失敗時は `503`） |

### リクエスト共通パラメータ

| フィールド | 型 | デフォルト | 説明 |
| :--- | :--- | :--- | :--- |
| `header` | object \| null | `null` | `{ title, subtitle?, style?: "boxed" \| "banner" \| "simple" }`。省電力・低発熱の `"boxed"` が既定。 |
| `blocks` | array | `[]` | 下記ブロックオブジェクトの配列（最大 200 件）。 |
| `footer` | string \| null | `"ZiriZiriDTP * SWS-PT1"` | フッター文字列。 |
| `show_datetime` | bool | `true` | 印刷日時印字の有無。 |
| `datetime_position` | `"header"` \| `"footer"` | `"footer"` | 印刷日時の配置位置。 |
| `show_cut_line` | bool | `true` | 末尾のキリトリ線印字の有無。 |
| `density` | int (0〜7) | `1` | 印字濃度。 |
| `feed` | int (0〜200) | `40` | 印刷後の送り余白（ライン）。 |

### ブロック種別一覧

| `type` | 主なフィールド | 用途 |
| :--- | :--- | :--- |
| `section` | `title`, `badge?`, `style?: "underline" \| "bar"` | 種別見出し＋右寄せバッジ |
| `number_row` | `label?`, `numbers[]`, `per_row?=4`, `zero_pad?=2`, `checkbox?=true`, `checked?=false`, `layout?: "auto" \| "inline" \| "stacked"`, `note?` | 数字列を大きく均等グリッド表示（例: 横4つ×最大2段） |
| `item_row` | `label?`, `text`, `checkbox?=false`, `checked?=false`, `bold?=false`, `font_size?=16` | ラベル付きテキスト・チェック項目 |
| `key_value` | `key`, `value`, `bold?=false`, `font_size?=15` | 左右揃えの集計行（口数・金額等） |
| `grid_group` | `grids: [{ label?, checkbox?, checked?, rows[][], highlight_cells?[][] }]`, `columns?: 1 \| 2` | 格子表（3×3 ビンゴカード等、指定セル反転可） |
| `text` | `text`, `align?: "left" \| "center" \| "right"`, `bold?=false`, `font_size?=14` | 汎用テキストメモ |
| `divider` | `style?: "solid" \| "dashed" \| "double" \| "cut"` | 区切り線（`"cut"` は途中キリトリ線＆冷却ポーズ位置） |
| `qr` | `data`, `caption?`, `max_size?=180` | 中央揃え QR コード＋キャプション |

- 高さが `MAX_IMAGE_HEIGHT` を超えるリクエストは `400 Bad Request` を返します。
- 高さが 1,200px を超える長尺ドキュメントでは、ブロック境界に自動で冷却ポーズ（`pause_chunks`）が挿入されます。

---

## 4. Beat46 向けサンプル JSON（14口 / 横4つ×2段）

```json
{
  "header": {
    "title": "★ BEAT46 買い目メモ ★",
    "subtitle": "2027 W01 (1/4〜1/8) / 人間 vs CPU",
    "style": "boxed"
  },
  "blocks": [
    { "type": "section", "title": "ロト7", "badge": "金曜 / ¥300×2" },
    { "type": "number_row", "label": "人間", "numbers": [3, 8, 14, 21, 27, 33, 37], "per_row": 4 },
    { "type": "number_row", "label": "CPU",  "numbers": [2, 11, 19, 24, 28, 31, 36], "per_row": 4 },

    { "type": "section", "title": "ロト6", "badge": "木曜 / ¥200×2" },
    { "type": "number_row", "label": "人間", "numbers": [5, 12, 18, 25, 33, 41], "per_row": 4 },
    { "type": "number_row", "label": "CPU",  "numbers": [1, 9, 17, 22, 30, 42], "per_row": 4 },

    { "type": "section", "title": "ミニロト", "badge": "火曜 / ¥200×4" },
    { "type": "number_row", "label": "人間 #1", "numbers": [4, 11, 15, 23, 29], "per_row": 4 },
    { "type": "number_row", "label": "人間 #2", "numbers": [2, 7, 19, 24, 31], "per_row": 4 },
    { "type": "number_row", "label": "CPU #1",  "numbers": [1, 8, 14, 22, 28], "per_row": 4 },
    { "type": "number_row", "label": "CPU #2",  "numbers": [5, 10, 18, 26, 30], "per_row": 4 },

    { "type": "section", "title": "ビンゴ5", "badge": "水曜 / ¥200×6" },
    { "type": "number_row", "label": "人間 #1", "numbers": [2, 8, 14, 18, 24, 28, 33, 39], "per_row": 4 },
    { "type": "number_row", "label": "人間 #2", "numbers": [1, 7, 13, 17, 23, 27, 32, 38], "per_row": 4 },
    { "type": "number_row", "label": "人間 #3", "numbers": [4, 9, 12, 19, 22, 29, 34, 37], "per_row": 4 },
    { "type": "number_row", "label": "CPU #1",  "numbers": [1, 9, 15, 16, 22, 27, 34, 40], "per_row": 4 },
    { "type": "number_row", "label": "CPU #2",  "numbers": [3, 6, 11, 20, 25, 26, 35, 36], "per_row": 4 },
    { "type": "number_row", "label": "CPU #3",  "numbers": [5, 10, 14, 18, 21, 30, 31, 40], "per_row": 4 },

    { "type": "divider", "style": "solid" },
    { "type": "key_value", "key": "合計口数", "value": "14口", "bold": true },
    { "type": "key_value", "key": "合計金額", "value": "¥3,000", "bold": true, "font_size": 17 }
  ],
  "footer": "Beat46 * Good Luck!",
  "show_datetime": true,
  "datetime_position": "footer",
  "show_cut_line": true,
  "density": 1,
  "feed": 40
}
```

---

## 5. ブラウザ JS (`fetch`) 連携例

```javascript
const PRINTER_BASE = "http://localhost:8080";

// 1. 画面表示時: サーバー稼働チェック（BLE 非接触・高速）
async function canReachPrinterServer() {
  try {
    const res = await fetch(`${PRINTER_BASE}/api/health`);
    if (!res.ok) return false;
    const data = await res.json();
    return data.status === "ok" && data.capabilities.includes("document");
  } catch {
    return false;
  }
}

// 2. プレビュー取得
async function fetchPreview(docPayload) {
  const res = await fetch(`${PRINTER_BASE}/api/preview/document`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(docPayload),
  });
  if (!res.ok) throw new Error(`プレビュー失敗: ${res.status}`);
  return await res.json(); // { preview: "data:image/png;base64,...", height, estimated_mm }
}

// 3. 印刷実行（事前に実機疎通チェックする場合）
async function printDocumentWithCheck(docPayload) {
  const healthRes = await fetch(`${PRINTER_BASE}/api/health?check_printer=true`);
  const health = await healthRes.json();
  if (!health.printable) {
    throw new Error(health.printer?.error || "プリンタが印刷可能状態ではありません");
  }
  const res = await fetch(`${PRINTER_BASE}/api/print/document`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(docPayload),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || `印刷失敗: ${res.status}`);
  }
  return await res.json(); // { status: "ok", chunks, battery }
}
```
