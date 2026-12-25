const box = document.createElement('pre');
box.id = 'v3-check';
box.style.cssText = 'padding:12px;border:2px solid #188038;white-space:pre-wrap';
box.textContent = 'V3: 差し込みスクリプトは動作。サービスワーカーの返事待ち';
document.body.prepend(box);

chrome.runtime.sendMessage('ping').then(
    (r) => {
      box.textContent = `V3: 差し込みスクリプト OK\n` +
          `V3: サービスワーカー ${r.worker ? 'OK' : 'NG'}\n` +
          `V3: 保存した回数 ${r.count}（再読み込みで増えれば OK）`;
    },
    (e) => { box.textContent = `V3: サービスワーカー NG ${e.message}`; });
