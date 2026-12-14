const job = JSON.parse(Buffer.from("__PAYLOAD__", "base64").toString());
const task = await taskSpace("Codex 交付 " + job.token);
const page = task.page("p1");
let sending = false;
let status = "retry";

async function deliver() {
  await page.goto("https://chatgpt.com/");
  const search = 'button[aria-label="搜索"],button[aria-label="Search"]';
  await page.waitForSelector(search, {timeout: 20000});
  await page.click(search);
  await page.fill('input[placeholder="搜索…"],input[placeholder="Search…"]', job.token);
  await page.waitForTimeout(4000);
  const matches = (await page.snapshot()).split("\n").filter(line =>
    line.includes("listboxoption") && line.includes(job.token));
  if (!matches.length) return "retry";
  if (matches.length !== 1) return "blocked";
  const url = matches[0].match(/url=(https:\/\/chatgpt\.com\/c\/[0-9a-f-]{36})\?/i)?.[1];
  if (!url) return "blocked";
  await page.goto(url);
  await page.waitForSelector("[data-response-body]", {timeout: 25000});
  await page.waitForTimeout(2000);
  const marker = "Codex 已交付 " + job.token;
  const verified = await page.evaluate(({token, marker}) => {
    const replies = Array.from(document.querySelectorAll("[data-response-body]"));
    const messages = document.querySelectorAll('[data-content-search-unit-key$=":user"]');
    if (Array.from(messages).some(el => el.innerText.startsWith(marker))) return "sent";
    const found = replies.filter(el => el.innerText.split("\n").some(s => s.trim() === token));
    if (found.length !== 1) return "blocked";
    const editor = document.querySelector('[contenteditable=true][role=textbox]');
    if (!editor || editor.innerText.trim() || document.querySelector('button[aria-label="停止"],button[aria-label="Stop"],button[aria-label^="移除“"]')) return "retry";
    return "ready";
  }, {token:job.token, marker});
  if (verified !== "ready") return verified;
  if (job.files.length) {
    await page.setInputFiles('input[type=file][aria-label="附加文件"],input[type=file][aria-label="Attach files"]', job.files);
    await page.waitForFunction(count =>
      document.querySelectorAll('button[aria-label^="移除“"],button[aria-label^="Remove "]').length === count &&
      !document.querySelector('[role=progressbar]') && !document.body.innerText.includes("正在上传…"),
      job.files.length, {timeout: 60000});
  }
  const editor = '[contenteditable=true][role=textbox]';
  if (await page.url() !== url || await page.evaluate(sel => document.querySelector(sel).innerText.trim(), editor)) return "blocked";
  await page.click(editor);
  await page.keyboard.insertText(marker + "\n以下是本机任务的结果，请按原需求处理。\n" + job.reply);
  const send = 'button[aria-label="发送"]:enabled,button[aria-label="Send"]:enabled';
  await page.waitForSelector(send, {timeout: 12000});
  if (await page.url() !== url) return "blocked";
  sending = true;
  await page.click(send);
  const observed = mark => Array.from(document.querySelectorAll('[data-content-search-unit-key$=":user"]'))
    .some(el => el.innerText.startsWith(mark));
  try {
    await page.waitForFunction(observed, marker, {timeout: 20000});
  } catch {
    // The send may already have succeeded. Recheck persisted history without another click.
    if (await page.url() !== url) return "uncertain";
    await page.reload();
    await page.waitForFunction(observed, marker, {timeout: 25000});
  }
  return "sent";
}

try {
  status = await deliver();
} catch (error) {
  status = sending ? "uncertain" : "retry";
  console.error(error.name, error.message.slice(0, 150));
} finally {
  console.log(status);
  await task.finish({keep: []});
}
