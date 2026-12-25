const box = document.createElement('pre');
box.id = 'v2-check';
box.style.cssText = 'padding:12px;border:2px solid #1a73e8;white-space:pre-wrap';
document.body.prepend(box);
const show = (text) => { box.textContent += `V2: ${text}\n`; };
const ask = (message) => new Promise((resolve, reject) => {
  chrome.runtime.sendMessage(message, (answer) => {
    const error = chrome.runtime.lastError;
    error ? reject(new Error(error.message)) : resolve(answer);
  });
});

(async () => {
  show('差し込みスクリプト OK');
  const image = new Image();
  const stopped = await new Promise((resolve) => {
    image.onload = image.onerror = resolve;
    image.src = `/v2-block-check?${Date.now()}`;
  }).then(() => ask('state'));
  show(`背景ページ ${stopped.page ? 'OK' : 'NG'}`);
  show(`通信の遮断 ${stopped.blocked > 0 ? 'OK' : 'NG'}（${stopped.blocked}回）`);
  const run = await ask('execute');
  show(`tabs.executeScript ${run.ok ? 'OK' : 'NG ' + run.error}`);
})().catch((e) => show(`NG ${e.message}`));
