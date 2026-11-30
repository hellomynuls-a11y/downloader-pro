# Downloader Pro

IDM-এর মতো ভিডিও ডাউনলোডার (Windows) + Chrome এক্সটেনশন। YouTube, TikTok (ওয়াটারমার্ক ছাড়া), Facebook, Instagram, Pinterest।

**Developer:** Mynul Hasan  
**Copyright © 2026 Mynul Hasan.** All rights reserved.

## ডাউনলোড ও ইনস্টল

1. এই repo-র **Releases** থেকে `Downloader-Pro-Setup.exe` নামান।
2. Setup চালান → Next → Install। (Windows "unknown publisher" দেখালে **More info → Run anyway**)
3. অ্যাপ খুলে লিংক পেস্ট করুন → কোয়ালিটি বাছুন → **Download**।

## Chrome এক্সটেনশন বসানো (একবারই)

1. Chrome-এ যান: `chrome://extensions`
2. উপরে ডান কোণে **Developer mode** চালু করুন।
3. **Load unpacked** → এই ফোল্ডার বাছুন:
   `C:\Users\<আপনার নাম>\AppData\Local\Programs\Downloader Pro\extension`
   (Start menu-তে "Downloader Pro - Chrome extension folder" শর্টকাটও আছে)
4. যেকোনো YouTube ভিডিও খুলুন। ভিডিওর উপরে ডান কোণে নীল **Download** বাটন আসবে।

> এক্সটেনশন কাজ করতে অ্যাপ চালু থাকতে হবে। জানালা বন্ধ করলেও অ্যাপ tray-তে (ঘড়ির পাশে) চলতে থাকে।

## ফিচার

- 144p থেকে 4K, আর MP3 / M4A (শুধু অডিও)
- **Speed Boost:** IDM-এর মতো ৮-১৬টা সংযোগে একসাথে ডাউনলোড (Settings → Speed boost)
- ডাউনলোড কিউ, Pause / Resume / Cancel, স্পিড আর বাকি সময়
- MP3: আলাদা MP3 বাটন, ভিডিওর সাথে MP3, আর আগে নামানো ভিডিও থেকে MP3
- পুরো প্লেলিস্ট একসাথে
- সাবটাইটেল (English/Bangla), একসাথে কয়টা ডাউনলোড চলবে তা ঠিক করা
- Windows চালু হলে নিজে থেকেই চালু হওয়া
- Chrome: ভিডিওর উপর Download বাটন, টুলবার পপআপ, রাইট-ক্লিক মেনু

## আপডেট

YouTube মাঝে মাঝে নিজের সিস্টেম বদলায়। তাই GitHub Actions প্রতি সোমবার সর্বশেষ yt-dlp দিয়ে নতুন Setup বানায়। কোনো ভিডিও ডাউনলোড না হলে Releases থেকে সর্বশেষ Setup নামিয়ে আবার ইনস্টল করুন। আপনার সেটিংস আর ডাউনলোড লিস্ট যেমন ছিল তেমনই থাকবে।

## প্রযুক্তি

Python + tkinter, [yt-dlp](https://github.com/yt-dlp/yt-dlp), ffmpeg, deno, PyInstaller, Inno Setup।
অ্যাপ `127.0.0.1:9614`-এ শুধু নিজের কম্পিউটারে একটা ছোট সার্ভার চালায়। শুধু Chrome এক্সটেনশন এতে রিকোয়েস্ট পাঠাতে পারে, অন্য কোনো ওয়েবসাইট পারে না।

> শুধু নিজের ভিডিও বা যেগুলো ডাউনলোডের অনুমতি আছে সেগুলোর জন্য ব্যবহার করুন।
