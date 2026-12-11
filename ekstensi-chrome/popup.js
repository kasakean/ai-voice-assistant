const startBtn = document.getElementById('start-btn');
const statusText = document.getElementById('status');

const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

if (!SpeechRecognition) {
  statusText.innerText = "Browser tidak mendukung fitur suara.";
} else {
  const recognition = new SpeechRecognition();
  recognition.lang = 'id-ID';
  recognition.interimResults = true; // Menampilkan teks secara langsung saat berbicara

  startBtn.addEventListener('click', () => {
    try {
      recognition.start();
      statusText.innerText = "Mendengarkan... Silakan bicara.";
    } catch (e) {
      statusText.innerText = "Sudah mendengarkan, silakan bicara...";
    }
  });

  // Menampilkan error jika mikrofon diblokir atau tidak terdeteksi
  recognition.onerror = (event) => {
    statusText.innerText = `Error Mikrofon: ${event.error}`;
  };

  recognition.onresult = async (event) => {
    const transcript = Array.from(event.results)
      .map(result => result[0].transcript)
      .join('');
    
    statusText.innerText = `Terdengar: "${transcript}"`;

    // Eksekusi perintah hanya setelah selesai berbicara (isFinal)
    if (event.results[0].isFinal) {
      const command = transcript.toLowerCase();

      // 1. KONTROL YOUTUBE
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
          statusText.innerText = "Eksekusi YouTube berhasil!";
        } else {
          statusText.innerText = "Tab YouTube tidak ditemukan.";
        }
      }

      // 2. SCROLL HALAMAN
      else if (command.includes("scroll bawah") || command.includes("lanjut")) {
        const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
        chrome.scripting.executeScript({
          target: { tabId: tab.id },
          func: () => window.scrollBy({ top: 700, behavior: 'smooth' })
        });
        statusText.innerText = "Scroll berhasil!";
      }

      // 3. SEARCHING GOOGLE
      else if (command.startsWith("cari ")) {
        const query = command.replace("cari ", "");
        chrome.tabs.create({ url: `https://www.google.com/search?q=${encodeURIComponent(query)}` });
      }

      // 4. KIRIM KE CODESPACES (GANTI URL DI BAWAH DENGAN URL CODESPACES KAMU)
      else if (command.includes("buat excel") || command.includes("buat ppt") || command.includes("buat pdf")) {
        statusText.innerText = "Mengirim ke server AI...";
        try {
          const response = await fetch('https://orange-adventure-5gvq9p6pj75jcvppp-8000.app.github.dev/execute', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ prompt: command })
          });
          const data = await response.json();
          statusText.innerText = data.status || "Dokumen selesai dibuat!";
        } catch (err) {
          statusText.innerText = "Gagal terhubung ke server Codespaces.";
        }
      }
    }
  };
}