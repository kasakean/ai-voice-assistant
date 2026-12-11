const startBtn = document.getElementById('start-btn');
const statusText = document.getElementById('status');

// Inisialisasi pengenalan suara bawaan browser
const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
const recognition = new SpeechRecognition();
recognition.lang = 'id-ID'; // Bahasa Indonesia

startBtn.addEventListener('click', () => {
  recognition.start();
  statusText.innerText = "Mendengarkan...";
});

recognition.onresult = async (event) => {
  const command = event.results[0][0].transcript.toLowerCase();
  statusText.innerText = `Perintah: "${command}"`;

  // 1. KONTROL YOUTUBE (Play / Pause di tab YouTube yang sedang terbuka)
  if (command.includes("putar") || command.includes("pause") || command.includes("jeda")) {
    const tabs = await chrome.tabs.query({ url: "*://www.youtube.com/*" });
    if (tabs.length > 0) {
      chrome.scripting.executeScript({
        target: { tabId: tabs[0].id },
        func: () => {
          const video = document.querySelector('video');
          if (video) video.paused ? video.play() : video.pause();
        }
      });
    }
  }

  // 2. SCROLL TIKTOK / HALAMAN AKTIF
  else if (command.includes("scroll bawah") || command.includes("lanjut")) {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    chrome.scripting.executeScript({
      target: { tabId: tab.id },
      func: () => window.scrollBy({ top: 700, behavior: 'smooth' })
    });
  }

  // 3. SEARCHING DI GOOGLE
  else if (command.startsWith("cari ")) {
    const query = command.replace("cari ", "");
    chrome.tabs.create({ url: `https://www.google.com/search?q=${encodeURIComponent(query)}` });
  }

  // 4. PEMBUATAN DOKUMEN & INTEGRASI APLIKASI (Kirim ke Backend Python)
  else if (command.includes("buat excel") || command.includes("buat ppt") || command.includes("buat pdf")) {
    statusText.innerText = "Memproses dokumen via AI...";
    await fetch('https://orange-adventure-5gvq9p6pj75jcvppp-8000.app.github.dev/', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ prompt: command })
    });
    statusText.innerText = "Dokumen selesai dibuat!";
  }
};