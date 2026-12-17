/**
 * The look every Bede email shares (owner report 2026-12-16: the trial email
 * arrived with no logo and no colors, reading as plain text). Same palette,
 * logo and type as agnusdei.ai and licensing.agnusdei.ai, written the way
 * email clients need it: one table-based column, every style inline (Gmail
 * and Outlook drop most <style> rules), the logo as a hosted PNG with a
 * width and height (SVG and data: images are refused by the large clients),
 * and nothing that depends on the image loading. Many clients hold images
 * until the reader allows them, so the header also names Bede in text.
 *
 * A plain-text copy of every email is made from the same HTML
 * (`htmlToText`), so a client that shows text only, and a spam filter that
 * checks for one, both get the same words.
 */

/** agnusdei.ai's palette (`site/assets/cohesive-theme.css`, `--bede-*`). The
 * test reads that file and fails if a value here drifts from it. */
export const EMAIL_COLORS = {
  ink: "#1b2b3b",
  inkSoft: "#394957",
  paper: "#fbf8f1",
  paperWarm: "#f2ecdf",
  gold: "#92703b",
  goldLight: "#e3c982",
  forest: "#415744",
  forestDeep: "#304333",
  muted: "#536067",
  rule: "#d9d0c0",
} as const;

export const SITE_URL = "https://agnusdei.ai";
/** The same logo licensing.agnusdei.ai's header shows. 400 x 438 pixels, so
 * 54 wide is 59 high. */
export const LOGO_URL = `${SITE_URL}/assets/agnus-dei-logo.png`;

const SERIF = "Georgia, Cambria, 'Times New Roman', serif";
const SANS = "system-ui, -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif";
const MONO = "ui-monospace, Menlo, Consolas, 'Courier New', monospace";

const C = EMAIL_COLORS;

const STYLE = {
  p: `margin:0 0 16px;font-family:${SERIF};font-size:16px;line-height:1.55;color:${C.ink};`,
  a: `color:${C.forest};text-decoration:underline;`,
  strong: `color:${C.ink};font-weight:bold;`,
};

/** Inline the house styles into a body written as plain <p>, <a> and
 * <strong>. Only those bare tags are touched, so a template that styles one
 * element itself (the key block, the button) keeps its own styles. */
function styleBody(html: string): string {
  return html
    .replace(/<p>/g, `<p style="${STYLE.p}">`)
    .replace(/<a href=/g, `<a style="${STYLE.a}" href=`)
    .replace(/<strong>/g, `<strong style="${STYLE.strong}">`);
}

/** The download button: dark green with gold text, the site's own pairing,
 * with the address written out beneath it for a client that shows no
 * buttons. */
export function emailButton(href: string, label: string): string {
  return [
    `<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:4px 0 12px;"><tr>`,
    `<td style="background:${C.forestDeep};border-radius:4px;">`,
    `<a style="display:inline-block;padding:12px 22px;font-family:${SANS};font-size:15px;font-weight:bold;color:${C.goldLight};text-decoration:none;" href="${href}">${label}</a>`,
    `</td></tr></table>`,
    // The plain-text copy already gives the address beside the button's label.
    `<p data-plain="omit" style="margin:0 0 16px;font-family:${SANS};font-size:13px;line-height:1.5;color:${C.muted};">${href}</p>`,
  ].join("");
}

/** The license key on its own, in a box, so it reads as one thing to copy.
 * `break-all` lets a long key wrap on a phone instead of running off it. */
export function emailKeyBlock(label: string, key: string): string {
  return [
    `<p style="margin:0 0 6px;font-family:${SANS};font-size:13px;font-weight:bold;letter-spacing:0.04em;text-transform:uppercase;color:${C.gold};">${label}</p>`,
    `<p style="margin:0 0 18px;padding:14px 16px;background:${C.paperWarm};border:1px solid ${C.rule};border-radius:4px;font-family:${MONO};font-size:13px;line-height:1.5;color:${C.ink};word-break:break-all;">${key}</p>`,
  ].join("");
}

/** A full email document around `body`. `preheader` is the line an inbox
 * shows beside the subject; without it the inbox shows the header text. */
export function emailLayout(input: { body: string; preheader: string; supportEmail: string }): string {
  const support = input.supportEmail;
  return [
    "<!doctype html>",
    `<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light"><title>Bede</title></head>`,
    `<body style="margin:0;padding:0;background:${C.paperWarm};">`,
    `<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:${C.paperWarm};">${input.preheader}</div>`,
    `<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background:${C.paperWarm};"><tr><td align="center" style="padding:24px 12px;">`,
    `<table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:600px;background:${C.paper};border:1px solid ${C.rule};border-radius:6px;">`,
    // Header: logo, then the names in text, then the gold rule.
    `<tr><td style="padding:24px 32px 18px;border-bottom:3px solid ${C.gold};">`,
    `<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>`,
    `<td valign="middle" style="padding-right:14px;"><a href="${SITE_URL}/"><img src="${LOGO_URL}" width="54" height="59" alt="Agnus Dei" style="display:block;border:0;"></a></td>`,
    `<td valign="middle"><div style="font-family:${SERIF};font-size:24px;line-height:1.1;color:${C.ink};">Bede</div>`,
    `<div style="margin-top:4px;font-family:${SANS};font-size:11px;letter-spacing:0.16em;text-transform:uppercase;color:${C.gold};">Agnus Dei Technologies</div></td>`,
    `</tr></table></td></tr>`,
    // Body.
    `<tr><td style="padding:28px 32px 12px;">${styleBody(input.body)}</td></tr>`,
    // Footer.
    `<tr><td style="padding:18px 32px 24px;border-top:1px solid ${C.rule};font-family:${SANS};font-size:13px;line-height:1.5;color:${C.muted};">`,
    `Bede is made by Agnus Dei Technologies. Questions go to <a href="mailto:${support}" style="color:${C.forest};">${support}</a>. `,
    `<a href="${SITE_URL}/" style="color:${C.forest};">agnusdei.ai</a>`,
    `</td></tr>`,
    `</table></td></tr></table></body></html>`,
  ].join("\n");
}

const ENTITIES: Record<string, string> = {
  "&amp;": "&",
  "&lt;": "<",
  "&gt;": ">",
  "&quot;": '"',
  "&#39;": "'",
  "&mdash;": "—",
  "&nbsp;": " ",
};

/** The plain-text copy of an email: the words of the HTML, a link written as
 * "label (address)" when the two differ, one blank line between blocks. The
 * hidden preheader and the head are left out. */
export function htmlToText(html: string): string {
  let s = html;
  s = s.replace(/<head>[\s\S]*?<\/head>/i, "");
  s = s.replace(/<div style="display:none[^"]*">[\s\S]*?<\/div>/i, "");
  s = s.replace(/<p data-plain="omit"[^>]*>[\s\S]*?<\/p>/gi, "");
  s = s.replace(/<a\b[^>]*href="([^"]*)"[^>]*>([\s\S]*?)<\/a>/gi, (_m, href: string, label: string) => {
    const text = label.replace(/<[^>]+>/g, "").trim();
    const target = href.replace(/^mailto:/i, "");
    // An image-only link (the logo) says nothing in text.
    if (text === "") return "";
    const bare = (u: string) => u.replace(/^https?:\/\//i, "").replace(/\/+$/, "");
    return bare(text) === bare(target) ? target : `${text} (${target})`;
  });
  s = s.replace(/<\/(p|div|td|tr|h[1-6]|li)>/gi, "\n\n").replace(/<br\s*\/?>/gi, "\n");
  s = s.replace(/<[^>]+>/g, "");
  s = s.replace(/&[a-z#0-9]+;/gi, (e) => ENTITIES[e] ?? e);
  return s
    .split("\n")
    .map((line) => line.replace(/[ \t]+/g, " ").trim())
    .join("\n")
    .replace(/\n{3,}/g, "\n\n")
    .trim();
}
