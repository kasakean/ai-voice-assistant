const startBtn = document.getElementById('start-btn');
const statusText = document.getElementById('status');

// Fungsi Text-to-Speech (Suara Balasan AI)
function speak(text) {
  window.speechSynthesis.cancel(); // Hentikan suara sebelumnya jika masih bicara
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = 'id-ID'; // Bahasa Indonesia
  utterance.rate = 1.05;    // Kecepatan bicara normal-sedikit cepat
  utterance.pitch = 1.0;    // Nada suara natural
  window.speechSynthesis.speak(utterance);
}

const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

if (!SpeechRecognition) {
  statusText.innerText = "Browser tidak mendukung fitur suara.";
} else {
  const recognition = new SpeechRecognition();
  recognition.lang = 'id-ID';
  recognition.interimResults = true;

  startBtn.addEventListener('click', () => {
    window.speechSynthesis.cancel(); // Diamkan AI saat tombol diklik untuk bicara
    try {
      recognition.start();
      statusText.innerText = "Mendengarkan... Silakan bicara.";
    } catch (e) {
      statusText.innerText = "Sudah mendengarkan, silakan bicara...";
    }
  });

  recognition.onerror = (event) => {
    statusText.innerText = `Error Mikrofon: ${event.error}`;
    speak("Maaf, mikrofon tidak dapat diakses.");
  };

  recognition.onresult = async (event) => {
    const transcript = Array.from(event.results)
      .map(result => result[0].transcript)
      .join('');
    
    statusText.innerText = `Terdengar: "${transcript}"`;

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
              if (video) {
                video.paused ? video.play() : video.pause();
                return video.paused ? "dijeda" : "diputar";
              }
              return null;
            }
          }, (results) => {
            const statusVideo = results?.[0]?.result;
            if (statusVideo) {
              const pesan = `Siap, video YouTube berhasil ${statusVideo}.`;
              statusText.innerText = pesan;
              speak(pesan);
            }
          });
        } else {
          const pesan = "Tab YouTube tidak ditemukan.";
          statusText.innerText = pesan;
          speak(pesan);
        }
      }

      // 2. SCROLL HALAMAN
      else if (command.includes("scroll bawah") || command.includes("lanjut")) {
        const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
        chrome.scripting.executeScript({
          target: { tabId: tab.id },
          func: () => window.scrollBy({ top: 700, behavior: 'smooth' })
        });
        const pesan = "Menggulir ke bawah.";
        statusText.innerText = pesan;
        speak(pesan);
      }

      // 3. SEARCHING GOOGLE
      else if (command.startsWith("cari ")) {
        const query = command.replace("cari ", "");
        chrome.tabs.create({ url: `https://www.google.com/search?q=${encodeURIComponent(query)}` });
        const pesan = `Mencari ${query} di Google.`;
        statusText.innerText = pesan;
        speak(pesan);
      }

      // 4. PERINTAH LAIN & PEMBUATAN DOKUMEN (Kirim ke Codespaces)
      // Catatan: Semua perintah di luar 3 aksi di atas akan langsung dijawab oleh server AI!
      else {
        statusText.innerText = "AI sedang berpikir...";
        try {
          // GANTI URL DI BAWAH DENGAN URL CODESPACES KAMU
          const response = await fetch('https://orange-adventure-5gvq9p6pj75jcvppp-8000.app.github.dev/execute', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ prompt: command })
          });
          const data = await response.json();
          const balasan = data.reply || data.status || "Perintah selesai dijalankan.";
          statusText.innerText = balasan;
          speak(balasan); // AI membacakan jawaban dari server!
        } catch (err) {
          const pesanError = "Gagal terhubung ke server AI di Codespaces.";
          statusText.innerText = pesanError;
          speak(pesanError);
        }
      }
    }
  };
}