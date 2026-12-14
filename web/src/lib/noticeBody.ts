/** HTML の要素のうち、後ろで改行して読ませるもの。 */
const BLOCK_ELEMENTS =
  "address, article, aside, blockquote, dd, div, dl, dt, figcaption, figure, footer, h1, h2, h3, h4, h5, h6, header, hr, li, main, nav, ol, p, pre, section, table, tr, ul";
/** 表のセルは、同じ行の隣のセルと区切る。 */
const CELL_ELEMENTS = "td, th";
/** HTML が空白として扱う文字の並び (全角スペースは含まない)。 */
const HTML_WHITESPACE = /[ \t\n\r\f]+/gu;
/** 行の端にある HTML の空白。段落の先頭の全角スペース (字下げ) は残す。 */
const LINE_EDGE_WHITESPACE = /^[ \t]+|[ \t]+$/gu;
/** 画面に表示されない要素。中身を本文に含めない。 */
const HIDDEN_ELEMENTS = "script, style, template, noscript";
/**
 * 本文の中でリンクを置いた位置の印。HTML の parser は本文の文字の NUL を取り除くか U+FFFD に置き換えるので、
 * 本文の文字と取り違えない。
 */
const LINK_MARK = "\u0000";

/** `text` を、`LINK_MARK` の位置に `links` を順に置いた部分に分ける。 */
function splitAtLinks(text: string, links: { href: string; text: string }[]): BodyPart[] {
  const parts: BodyPart[] = [];
  let start = 0;
  // 印で区切った文の i 番目の後に i 番目のリンクがある。最後の文の後には無い。
  for (const [index, piece] of text.split(LINK_MARK).entries()) {
    if (piece !== "") {
      parts.push({ start, text: piece, href: null });
    }
    start += piece.length;
    const link = links[index];
    if (link !== undefined) {
      parts.push({ start, ...link });
      start += LINK_MARK.length;
    }
  }
  return parts;
}

/** 本文の一部。`href` があれば、`text` をその URL へのリンクとして出す。`start` は本文の中の位置で、部分ごとに異なる。 */
export interface BodyPart {
  start: number;
  text: string;
  href: string | null;
}

/**
 * お知らせの本文の HTML を、プレーンテキストとリンクに分ける。HTML はクラウドが返す値なので、画面の DOM には入れない
 * (DOMParser で作った文書はスクリプトを実行せず、画像なども読み込まない)。リンクは http(s) のものだけを残し、
 * ほかは文字として出す。
 */
export function noticeBody(html: string): BodyPart[] {
  const document_ = new DOMParser().parseFromString(html, "text/html");
  // ソースの改行やインデントは、ブラウザでは空白 1 つとして描かれるので、そのとおりにまとめる。
  // 改行は、下で段落と <br> の位置にだけ入れる。全角スペースは HTML の空白ではないので残す。
  const walker = document_.createTreeWalker(document_.body, NodeFilter.SHOW_TEXT);
  for (let node = walker.nextNode(); node !== null; node = walker.nextNode()) {
    node.textContent = (node.textContent ?? "").replaceAll(HTML_WHITESPACE, " ");
  }
  for (const hidden of document_.body.querySelectorAll(HIDDEN_ELEMENTS)) {
    hidden.remove();
  }
  for (const cell of document_.body.querySelectorAll(CELL_ELEMENTS)) {
    cell.append("\t");
  }
  for (const br of document_.body.querySelectorAll("br")) {
    br.replaceWith("\n");
  }
  for (const block of document_.body.querySelectorAll(BLOCK_ELEMENTS)) {
    block.append("\n");
  }
  // リンクの中の改行と区切りも残すよう、改行を入れた後に置き換える。
  const links: { href: string; text: string }[] = [];
  for (const anchor of document_.body.querySelectorAll("a[href]")) {
    const href = safeLink(anchor.getAttribute("href"));
    // 入れ子のリンク (SVG の中など) は、外側を置き換えた時点で文書から外れているので、外側の文字に含める。
    if (href !== null && anchor.isConnected) {
      const text = anchor.textContent ?? "";
      links.push({ href, text: text.trim() === "" ? href : text });
      anchor.replaceWith(LINK_MARK);
    }
  }
  const text = (document_.body.textContent ?? "")
    .split("\n")
    .map((line) => line.replaceAll(LINE_EDGE_WHITESPACE, ""))
    .join("\n")
    .replaceAll(/\n{3,}/gu, "\n\n")
    .replaceAll(/^\n+|\n+$/gu, "");
  return splitAtLinks(text, links);
}

/**
 * お知らせのリンクは Panasonic のクラウドが返す値なので、http(s) のものだけをリンクにする (javascript: などを開かせない)。
 * 元の文字列ではなく、検査した URL を返す (`https:example.com` のような文字列は、href ではこの画面の URL を基準に解決され、検査したものと別の URL を指しうる)。
 */
export function safeLink(url: string | null): string | null {
  if (url === null) {
    return null;
  }
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" || parsed.protocol === "http:" ? parsed.href : null;
  } catch {
    return null;
  }
}
