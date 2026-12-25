// ページからの呼びかけに、これまでの回数を保存して返す。
chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message !== 'ping') return false;
  chrome.storage.local.get({count: 0}).then(async ({count}) => {
    await chrome.storage.local.set({count: count + 1});
    sendResponse({count: count + 1, worker: typeof window === 'undefined'});
  });
  return true;  // 返事は非同期
});
