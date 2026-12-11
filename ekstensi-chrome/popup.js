const startBtn = document.getElementById('start-btn');
const statusText = document.getElementById('status');

// GANTI DENGAN URL CODESPACES KAMU (Pastikan diakhiri dengan /execute)
const SERVER_URL = 'https://orange-adventure-5gvq9p6pj75jcvppp-8000.app.github.dev/execute';

function speak(text) {
  window.speechSynthesis.cancel();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = 'id-ID';
  utterance.rate = 1.05;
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
    window.speechSynthesis.cancel();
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
      statusText.innerText = "Memproses perintah...";
      try {
        const response = await fetch(SERVER_URL, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ prompt: transcript })
        });

        if (!response.ok) {
          throw new Error(`HTTP Error ${response.status}`);
        }

        const data = await response.json();

        // Tampilkan & ucapkan balasan dari Gemini
        statusText.innerText = data.reply;
        speak(data.reply);

        // EKSEKUSI AKSI DARI GEMINI
        if (data.action === "play_youtube") {
          const searchUrl = `https://www.youtube.com/results?search_query=${encodeURIComponent(data.query)}`;
          const newTab = await chrome.tabs.create({ url: searchUrl });

          chrome.tabs.onUpdated.addListener(function listener(tabId, info) {
            if (tabId === newTab.id && info.status === 'complete') {
              chrome.tabs.onUpdated.removeListener(listener);
              setTimeout(() => {
                chrome.scripting.executeScript({
                  target: { tabId: newTab.id },
                  func: () => {
                    const firstVideo = document.querySelector('ytd-video-renderer a#video-title');
                    if (firstVideo) firstVideo.click();
                  }
                });
              }, 1500);
            }
          });
        } 
        else if (data.action === "toggle_youtube") {
          const tabs = await chrome.tabs.query({ url: "*://www.youtube.com/*" });
          if (tabs.length > 0) {
            chrome.scripting.executeScript({
              target: { tabId: tabs[0].id },
              func: () => {
                const video = document.querySelector('video');
                if (video) video.paused ? video.play() : video.pause();
              }
            });
          } else {
            statusText.innerText = "Tab YouTube tidak ditemukan.";
          }
        } 
        else if (data.action === "search_google") {
          chrome.tabs.create({ url: `https://www.google.com/search?q=${encodeURIComponent(data.query)}` });
        } 
        else if (data.action === "scroll_down") {
          const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
          if (tab && tab.url && tab.url.startsWith("http")) {
            chrome.scripting.executeScript({
              target: { tabId: tab.id },
              func: () => window.scrollBy({ top: 700, behavior: 'smooth' })
            });
          } else {
            statusText.innerText = "Tidak bisa scroll di halaman sistem Chrome.";
          }
        }

      } catch (err) {
        statusText.innerText = `Error: ${err.message}`;
        speak("Maaf, terjadi kesalahan koneksi ke server.");
      }
    }
  };
}