const job = JSON.parse(Buffer.from("__PAYLOAD__", "base64").toString());
const task = await taskSpace("Codex 交付 " + job.token);
const page = task.page("p1");
const navigation = {waitUntil: "domcontentloaded", timeout: 30000};
let phase = "search";
let sending = false;
let status = "retry";

async function deliver() {
  await page.goto("https://chatgpt.com/", navigation);
  const search = 'button[aria-label="搜索"],button[aria-label="Search"]';
  await page.waitForSelector(search, {timeout: 20000});
  await page.click(search);
  await page.fill('input[placeholder="搜索…"],input[placeholder="Search…"]', job.token);
  await page.waitForTimeout(4000);
  const matches = (await page.snapshot()).split("\n").filter(line =>
    line.includes("listboxoption") && line.includes(job.token));
  const marker = "Codex 已交付 " + job.token;
  const candidates = new Set(matches.map(line =>
    line.match(/url=(https:\/\/chatgpt\.com\/c\/[0-9a-f-]{36})[?\]]/i)?.[1]).filter(Boolean));
  if (candidates.size > 1) return "blocked";
  // Search indexing may lag. Match the full random receipt in assistant text only.
  if (!candidates.size) {
    await page.keyboard.press("Escape");
    await page.waitForSelector('a[href*="/c/"]', {timeout: 15000});
  }
  const recent = await page.evaluate(() => Array.from(new Set(
    Array.from(document.links, link => link.href.split("?")[0])
      .filter(url => /^https:\/\/chatgpt\.com\/c\/[0-9a-f-]{36}$/i.test(url))
  )).slice(0, 4));
  phase = "match_receipt";
  const targets = [];
  for (const candidate of candidates.size ? candidates : recent) {
    await page.goto(candidate, navigation);
    try {
      await page.waitForSelector("[data-response-body]", {timeout: 14000});
    } catch {
      continue;
    }
    // Long conversations can hydrate older replies before the latest one.
    await page.waitForFunction(token => Array.from(document.querySelectorAll("[data-response-body]"))
      .some(el => el.innerText.includes(token)), job.token, {timeout: 6500}).catch(() => false);
    if (await page.url() !== candidate) continue;
    const match = await page.evaluate(token => Array.from(document.querySelectorAll("[data-response-body]"))
      .some(el => el.innerText.split("\n").some(line => line.trim() === token)), job.token);
    if (match) targets.push(candidate);
  }
  if (!targets.length) return "retry";
  if (targets.length !== 1) return "blocked";
  const url = targets[0];
  if (await page.url() !== url) {
    await page.goto(url, navigation);
    await page.waitForSelector("[data-response-body]", {timeout: 20000});
    await page.waitForFunction(token => Array.from(document.querySelectorAll("[data-response-body]"))
      .some(el => el.innerText.includes(token)), job.token, {timeout: 20000});
  }
  phase = "check_composer";
  const verified = await page.evaluate(({token, marker}) => {
    const replies = Array.from(document.querySelectorAll("[data-response-body]"));
    const messages = document.querySelectorAll('[data-content-search-unit-key$=":user"]');
    if (Array.from(messages).some(el => el.innerText.startsWith(marker))) return "sent";
    const found = replies.filter(el => el.innerText.split("\n").some(s => s.trim() === token));
    if (found.length !== 1) return "blocked";
    const editor = document.querySelector('[contenteditable=true][role=textbox]');
    if (!editor || editor.innerText.trim() || document.querySelector('button[aria-label="停止"],button[aria-label="Stop"],form button[aria-label^="移除“"],form button[aria-label^="移除 "]')) return "retry";
    return "ready";
  }, {token:job.token, marker});
  if (verified !== "ready") return verified;
  if (job.files.length) {
    phase = "upload";
    await page.setInputFiles('input[type=file][aria-label="附加文件"],input[type=file][aria-label="Attach files"]', job.files);
    // Removal controls appear before large uploads are usable.
    await page.waitForFunction(count => {
      const labels = Array.from(document.querySelectorAll("form button[aria-label]"),
        button => button.ariaLabel);
      const names = labels.filter(label => /^(移除“|移除 |Remove )/.test(label))
        .map(label => label.replace(/^(移除“|移除 |Remove )/, "").replace(/”$/, ""));
      return names.length === count && names.every(name => labels.includes(name)) &&
        !document.querySelector("form [role=progressbar]");
    }, job.files.length, {timeout: 180000});
  }
  const editor = '[contenteditable=true][role=textbox]';
  if (await page.url() !== url || await page.evaluate(sel => document.querySelector(sel).innerText.trim(), editor)) return "blocked";
  phase = "compose";
  await page.click(editor);
  const message = marker + "\n以下是本机任务的结果，请按原需求处理。\n" + job.reply;
  await page.keyboard.insertText(message);
  const attachmentNames = await page.evaluate(() => Array.from(
    document.querySelectorAll('form button[aria-label^="移除“"],form button[aria-label^="移除 "],form button[aria-label^="Remove "]'),
    button => button.ariaLabel));
  if (attachmentNames.length !== job.files.length) return "blocked";
  const send = 'button[aria-label="发送"]:enabled,button[aria-label="Send"]:enabled';
  await page.waitForSelector(send, {timeout: 12000});
  if (await page.url() !== url) return "blocked";
  phase = "send";
  sending = true;
  await page.click(send);
  const observed = mark => Array.from(document.querySelectorAll('[data-content-search-unit-key$=":user"]'))
    .some(el => el.innerText.startsWith(mark));
  // Allow the composer to clear its saved draft before closing the tab.
  await page.waitForFunction(observed, marker, {timeout: 60000});
  await page.waitForTimeout(6500);
  if (await page.url() !== url) return "uncertain";
  phase = "verify_history";
  await page.reload(navigation);
  await page.waitForFunction(observed, marker, {timeout: 60000});
  // ChatGPT can restore a draft even after persisting the sent message.
  // Only discard an exact duplicate of this delivery on this same page.
  if (await page.url() !== url) return "uncertain";
  const duplicate = await page.evaluate(({message, attachmentNames, editor}) => {
    const input = document.querySelector(editor);
    const normalize = text => text.replace(/\r\n/g, "\n").trim();
    if (!input || normalize(input.innerText) !== normalize(message)) return false;
    const buttons = Array.from(document.querySelectorAll(
      'form button[aria-label^="移除“"],form button[aria-label^="移除 "],form button[aria-label^="Remove "]'));
    if (buttons.some(button => !attachmentNames.includes(button.ariaLabel))) return false;
    for (const button of buttons) button.click();
    return true;
  }, {message, attachmentNames, editor});
  if (duplicate && await page.evaluate(({editor, message}) =>
    document.querySelector(editor)?.innerText.trim() === message.trim(), {editor, message})) {
    await page.click(editor);
    await page.keyboard.press("Meta+a");
    await page.keyboard.press("Backspace");
    await page.waitForTimeout(3500);
  }
  return "sent";
}

try {
  status = await deliver();
} catch (error) {
  status = sending ? "uncertain" : "retry";
  console.error(error.name, error.message.slice(0, 150));
} finally {
  console.log("delivery_phase=" + phase);
  console.log(status);
  await task.finish({keep: []});
}
