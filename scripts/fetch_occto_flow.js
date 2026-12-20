// 電力広域的運営推進機関（OCCTO）系統情報サービスの「情報ダウンロード」画面から、
// 東北-東京間連系線（相馬双葉幹線）の連系線潮流実績CSVを取得する。
//
// 画面はブラウザ操作が前提の作り（確認→実行→ダウンロードの3段階）なので、ヘッドレスChromeで画面を操作する。
// OCCTOは過度なアクセスを控えるよう告知しているため、1回の実行で取得する期間は最小限にし、
// 期間を分けるときは十分な間隔を空ける。
//
// 使い方: node scripts/fetch_occto_flow.js [開始日 YYYY-MM-DD] [終了日 YYYY-MM-DD]
//   省略時は保存済みデータの最終日の前日から昨日まで（日本時間）。
const fs = require('fs');
const path = require('path');
const puppeteer = require('puppeteer-core');

const ROOT = path.resolve(__dirname, '..');
const OUT = path.join(ROOT, 'data', 'raw', 'occto_flow_tohoku_tokyo.csv');
const TOP = 'https://occtonet3.occto.or.jp/public/dfw/RP11/OCCTO/SD/LOGIN_login';
const LINE_CHECKBOX = 'rkl2'; // 東北-東京間
const FLOW_RESULT_RADIO = 'rklDataKnd10'; // 連系線潮流実績
const CHROME = process.env.CHROME_PATH || '/usr/bin/google-chrome';
const sleep = ms => new Promise(r => setTimeout(r, ms));

const jstToday = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);
const addDays = (d, n) => new Date(Date.parse(d + 'T00:00:00Z') + n * 86400e3).toISOString().slice(0, 10);
const slash = d => d.replace(/-/g, '/');

function readExisting() {
  if (!fs.existsSync(OUT)) return { header: null, rows: new Map() };
  const lines = fs.readFileSync(OUT, 'utf8').split(/\r?\n/).filter(Boolean);
  const header = lines.shift();
  const rows = new Map();
  for (const l of lines) { const c = l.split(','); rows.set(c[1] + ' ' + c[2], l); }
  return { header, rows };
}

async function openDownloadWindow(browser) {
  const page = await browser.newPage();
  await page.goto(TOP, { waitUntil: 'networkidle2', timeout: 60000 });
  await sleep(1500);
  await page.evaluate(() => [...document.querySelectorAll('a')].find(a => a.textContent.trim() === 'ダウンロード情報').click());
  await sleep(1000);
  await page.evaluate(() => [...document.querySelectorAll('div[id^=menu1-7-] a')].find(a => a.textContent.trim() === '情報ダウンロード').click());
  for (let i = 0; i < 30; i++) {
    await sleep(1000);
    const w = (await browser.pages()).find(p => p.url().includes('CF01S010C'));
    if (w) return w;
  }
  throw new Error('情報ダウンロード画面が開きませんでした');
}

async function waitIdle(w) {
  for (let i = 0; i < 90; i++) {
    await sleep(1000);
    const ok = await w.evaluate(() => typeof jQuery !== 'undefined' && typeof sdAjax !== 'undefined'
      && !Object.values(sdAjax.nowSending || {}).some(Boolean) && jQuery('#mainPanel').is(':visible')).catch(() => false);
    if (ok) return;
  }
  throw new Error('画面の処理が終わりませんでした');
}

// データ種別を「連系線潮流実績」にする。選ぶと画面が再読み込みされるので、終わるまで待つ。
async function selectFlowResult(w) {
  for (let i = 0; i < 3; i++) {
    await w.evaluate(id => document.getElementById(id).click(), FLOW_RESULT_RADIO);
    await sleep(3000);
    await waitIdle(w);
    await sleep(2000);
    const knd = await w.evaluate(() => jQuery('input[name=rklDataKnd]:checked').val());
    if (knd === '11') return;
  }
  throw new Error('データ種別を選べませんでした');
}

async function downloadRange(w, from, to) {
  if ((await w.evaluate(() => jQuery('input[name=rklDataKnd]:checked').val())) !== '11') await selectFlowResult(w);
  await w.evaluate(({ cb, f, t }) => {
    const c = document.getElementById(cb);
    if (!c.checked) c.click();
    for (const [id, v] of [['rklNngpFrom', f], ['rklNngpTo', t]]) {
      const e = document.getElementById(id); e.value = v; e.dispatchEvent(new Event('change', { bubbles: true }));
    }
  }, { cb: LINE_CHECKBOX, f: slash(from), t: slash(to) });
  await sleep(500);
  const form = await w.evaluate(() => jQuery('#mainForm').serialize());
  if (!form.includes('rklDataKnd=11') || !form.includes('rkl2=02')) throw new Error('入力条件を設定できませんでした');
  await w.evaluate(() => document.getElementById('csvBtn').click()); // 確認
  await waitIdle(w);
  const conf = await w.evaluate(() => { const d = document.getElementById('_confMessageDiv'); return d ? d.innerText : ''; });
  if (!conf.includes('CSV')) {
    const err = await w.evaluate(() => document.body.innerText.match(/[^\n]*(エラー|入力|指定)[^\n]*/g) || []);
    throw new Error('CSV保存の確認が出ませんでした: ' + err.slice(0, 3).join(' / '));
  }
  // 画面は実行後にフォーム送信でダウンロードさせるが、送信は1回限り有効なので、
  // 画面側の送信を止めて同じ内容をこちらで送信し、CSVを受け取る。
  await w.evaluate(() => { HTMLFormElement.prototype.submit = function () {}; });
  await w.evaluate(() => csvPrintOk()); // 実行
  await waitIdle(w);
  const res = await w.evaluate(async () => { // ダウンロード
    common.setAction('reference', 'download');
    toRklEditMode();
    const body = commonUtil.rTrimToForm('#mainForm').serialize();
    const r = await fetch(location.href.split('?')[0], { method: 'POST', body, headers: { 'Content-Type': 'application/x-www-form-urlencoded' } });
    const buf = new Uint8Array(await r.arrayBuffer());
    let bin = ''; for (const c of buf) bin += String.fromCharCode(c);
    return { status: r.status, disp: r.headers.get('content-disposition') || '', b64: btoa(bin) };
  });
  if (res.status !== 200 || !res.disp.includes('attachment')) { const t = Buffer.from(res.b64, 'base64').toString('utf8').replace(/<[^>]+>/g,' ').replace(/\s+/g,' ').slice(0,300); throw new Error('CSVを取得できませんでした（' + res.status + '） ' + t); }
  const text = new TextDecoder('shift_jis').decode(Buffer.from(res.b64, 'base64'));
  if (!text.startsWith('連系線,対象日付,対象時刻')) throw new Error('CSVの形式が想定と違います: ' + text.slice(0, 120));
  return text;
}

(async () => {
  const existing = readExisting();
  let last = null;
  for (const k of existing.rows.keys()) { const d = k.slice(0, 10); if (!last || d > last) last = d; }
  const yesterday = addDays(jstToday(), -1);
  const from = process.argv[2] || (last ? addDays(last.replace(/\//g, '-'), -1) : '2025-04-01');
  const to = process.argv[3] || yesterday;
  if (from > to) { console.log('取得する期間がありません'); return; }

  let header = existing.header;
  const save = () => {
    const keys = [...existing.rows.keys()].sort();
    fs.writeFileSync(OUT, [header, ...keys.map(k => existing.rows.get(k))].join('\n') + '\n');
    return keys.length;
  };
  // 期間は同じ月の中に収める必要があるため、月ごとに分けて取得する。
  // 1か月取れるごとに保存し、失敗したら画面を開き直して1回だけやり直す。
  let browser = null, w = null;
  const open = async () => {
    if (browser) await browser.close().catch(() => {});
    browser = await puppeteer.launch({ executablePath: CHROME, headless: 'new', args: ['--no-sandbox', '--disable-gpu'] });
    w = await openDownloadWindow(browser);
    await waitIdle(w);
    await selectFlowResult(w);
  };
  try {
    await open();
    for (let s = from, n = 0; s <= to; n++) {
      const monthEnd = addDays(addDays(s.slice(0, 7) + '-01', 32).slice(0, 7) + '-01', -1);
      const e = monthEnd < to ? monthEnd : to;
      if (n) await sleep(15000);
      let text;
      try {
        text = await downloadRange(w, s, e);
      } catch (err) {
        console.log('やり直し', s, '〜', e, err.message);
        await sleep(30000);
        await open();
        text = await downloadRange(w, s, e);
      }
      const lines = text.split(/\r?\n/).filter(Boolean);
      header = lines.shift();
      for (const l of lines) { const c = l.split(','); existing.rows.set(c[1] + ' ' + c[2], l); }
      console.log('取得', s, '〜', e, lines.length, '行', '（累計', save(), '行）');
      s = addDays(e, 1);
    }
  } finally {
    if (browser) await browser.close().catch(() => {});
  }
})().catch(e => { console.error(e.message || e); process.exit(1); });
