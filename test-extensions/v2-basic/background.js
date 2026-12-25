// 確認用に自分で出した通信だけを止める。ほかの通信には触らない。
let blocked = 0;
chrome.webRequest.onBeforeRequest.addListener(
    () => {
      blocked++;
      chrome.browserAction.setBadgeText({text: String(blocked)});
      return {cancel: true};
    },
    {urls: ['https://example.com/*v2-block-check*']}, ['blocking']);

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  if (message === 'state') {
    sendResponse({blocked, page: typeof window === 'object'});
  } else if (message === 'execute') {
    // V2だけにある tabs.executeScript を試す。
    chrome.tabs.executeScript(sender.tab.id, {code: '1 + 1'}, (result) => {
      const error = chrome.runtime.lastError;
      sendResponse({ok: !error && result && result[0] === 2,
                    error: error && error.message});
    });
    return true;
  }
});
