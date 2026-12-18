const effortLabels = new Map([
  ['none', '关闭 · None'], ['minimal', '最小 · Minimal'], ['low', '低 · Low'],
  ['medium', '中 · Medium'], ['high', '高 · High'], ['xhigh', '超高 · XHigh'],
  ['max', '最大 · Max'], ['ultra', '极限 · Ultra'],
]);

// The server decides which levels exist. New levels keep their original names.
export function effortLabel(value: string): string {
  return effortLabels.get(value) ?? value;
}
