(function () {
  "use strict";

  var statusLine = document.getElementById("statusLine");
  var statusDetail = document.getElementById("statusDetail");
  var transcriptEl = document.getElementById("transcript");
  var startCallBtn = document.getElementById("startCallBtn");
  var endCallBtn = document.getElementById("endCallBtn");
  var micBtn = document.getElementById("micBtn");

  var bookingDoctor = document.getElementById("bookingDoctor");
  var bookingDate = document.getElementById("bookingDate");
  var bookingTime = document.getElementById("bookingTime");
  var bookingName = document.getElementById("bookingName");
  var bookingPhone = document.getElementById("bookingPhone");
  var bookingReceipt = document.getElementById("bookingReceipt");

  var ws = null;
  var callActive = false;
  var listening = false;
  var recognition = null;
  var micSupported = false;

  var STATUS_CLASS = {
    "Listening": "status-listening",
    "Thinking": "status-thinking",
    "Checking availability": "status-checking",
    "Booking": "status-booking",
    "Booking verified": "status-verified",
    "Waiting": "status-waiting",
    "Callback raised": "status-callback",
    "Ready": "status-ready"
  };

  function wsUrl() {
    var proto = window.location.protocol === "https:" ? "wss://" : "ws://";
    return proto + window.location.host + "/ws/call";
  }

  function setStatus(state, detail) {
    var label = state === "Ready" ? "Ready for a call." : state;
    statusLine.textContent = label;
    statusLine.className = "status-line " + (STATUS_CLASS[state] || "status-ready");
    statusDetail.textContent = detail || "";
  }

  function showError(message) {
    statusLine.textContent = message;
    statusLine.className = "status-line status-callback";
    statusDetail.textContent = "";
  }

  function scrollTranscript() {
    transcriptEl.scrollTop = transcriptEl.scrollHeight;
  }

  var lastTurnRole = "";
  var lastTurnText = "";

  function addTurn(role, text) {
    var idle = transcriptEl.querySelector(".idle-note");
    if (idle) { idle.remove(); }
    lastTurnRole = role;
    lastTurnText = text;
    var p = document.createElement("p");
    p.className = "turn " + (role === "caller" ? "turn-caller" : "turn-agent");
    var who = document.createElement("span");
    who.className = "who";
    who.textContent = role === "caller" ? "Caller" : "Agent";
    p.appendChild(who);
    p.appendChild(document.createTextNode(text));
    transcriptEl.appendChild(p);
    scrollTranscript();
  }

  function speak(text) {
    if (!("speechSynthesis" in window)) { return; }
    window.speechSynthesis.cancel();
    var utter = new SpeechSynthesisUtterance(text);
    utter.lang = "hi-IN";
    utter.rate = 1;
    var voices = window.speechSynthesis.getVoices();
    for (var i = 0; i < voices.length; i++) {
      if (voices[i].lang && voices[i].lang.toLowerCase().indexOf("hi") === 0) {
        utter.voice = voices[i];
        break;
      }
    }
    window.speechSynthesis.speak(utter);
  }

  function stopSpeaking() {
    if ("speechSynthesis" in window) { window.speechSynthesis.cancel(); }
  }

  function setBookingField(el, value) {
    el.textContent = value ? value : "Not booked yet.";
  }

  function updateBooking(msg) {
    var details = msg.details || {};
    setBookingField(bookingDoctor, details.doctor);
    setBookingField(bookingDate, details.date);
    setBookingField(bookingTime, details.time);
    setBookingField(bookingName, details.name);
    setBookingField(bookingPhone, details.phone);

    var receipt = msg.receipt;
    if (receipt && receipt.db_verified === true && receipt.booking_id) {
      bookingReceipt.textContent = "Booking verified. Booking id " + receipt.booking_id + ".";
      bookingReceipt.classList.add("verified");
    } else {
      bookingReceipt.textContent = "Not booked yet.";
      bookingReceipt.classList.remove("verified");
    }
  }

  function resetBookingPanel() {
    setBookingField(bookingDoctor, "");
    setBookingField(bookingDate, "");
    setBookingField(bookingTime, "");
    setBookingField(bookingName, "");
    setBookingField(bookingPhone, "");
    bookingReceipt.textContent = "Not booked yet.";
    bookingReceipt.classList.remove("verified");
  }

  function handleMessage(event) {
    var msg;
    try {
      msg = JSON.parse(event.data);
    } catch (e) {
      return;
    }
    if (!msg || !msg.type) { return; }

    if (msg.type === "status") {
      setStatus(msg.state, msg.detail);
    } else if (msg.type === "transcript") {
      addTurn(msg.role, msg.text);
    } else if (msg.type === "speak") {
      if (!(lastTurnRole === "agent" && lastTurnText === msg.text)) {
        addTurn("agent", msg.text);
      }
      speak(msg.text);
    } else if (msg.type === "booking") {
      updateBooking(msg);
    } else if (msg.type === "error") {
      showError(msg.message || "Something went wrong.");
    }
  }

  function connect() {
    ws = new WebSocket(wsUrl());
    ws.onmessage = handleMessage;
    ws.onclose = function () {
      ws = null;
      if (callActive) {
        showError("Connection to the backend closed.");
        setCallActive(false);
      }
    };
    ws.onerror = function () {
      showError("Could not connect to the backend. Is it running?");
    };
  }

  function send(obj) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(obj));
    }
  }

  function setCallActive(active) {
    callActive = active;
    startCallBtn.disabled = active;
    endCallBtn.disabled = !active;
    micBtn.disabled = !active;
    if (!active) {
      stopListening();
      stopSpeaking();
      micBtn.textContent = "Start listening";
      micBtn.classList.remove("listening");
    }
  }

  function setupRecognition() {
    var SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) {
      micSupported = false;
      return;
    }
    micSupported = true;
    recognition = new SR();
    recognition.lang = "hi-IN";
    recognition.continuous = false;
    recognition.interimResults = true;

    recognition.onresult = function (event) {
      var finalText = "";
      for (var i = event.resultIndex; i < event.results.length; i++) {
        if (event.results[i].isFinal) {
          finalText += event.results[i][0].transcript;
        }
      }
      if (finalText) {
        send({ type: "user_speech", text: finalText });
      }
    };

    recognition.onend = function () {
      listening = false;
      micBtn.textContent = "Start listening";
      micBtn.classList.remove("listening");
    };

    recognition.onerror = function (event) {
      listening = false;
      micBtn.textContent = "Start listening";
      micBtn.classList.remove("listening");
      if (event.error === "not-allowed") {
        showError("Microphone permission was denied. Please allow the mic and try again.");
      }
    };
  }

  function startListening() {
    if (!micSupported || !recognition) {
      showError("Voice input needs Chrome. Please open this page in Chrome and try again.");
      return;
    }
    try {
      recognition.start();
      listening = true;
      micBtn.textContent = "Stop listening";
      micBtn.classList.add("listening");
    } catch (e) {
      listening = false;
      micBtn.textContent = "Start listening";
      micBtn.classList.remove("listening");
    }
  }

  function stopListening() {
    if (recognition && listening) {
      try { recognition.stop(); } catch (e) { /* already stopped */ }
    }
    listening = false;
  }

  startCallBtn.addEventListener("click", function () {
    if (!ws || ws.readyState === WebSocket.CLOSED || ws.readyState === WebSocket.CLOSING) {
      connect();
    }
    var sendStart = function () {
      if (ws && ws.readyState === WebSocket.OPEN) {
        send({ type: "start_call" });
        setCallActive(true);
        var idle = transcriptEl.querySelector(".idle-note");
        if (idle) { idle.remove(); }
      } else {
        setTimeout(sendStart, 200);
      }
    };
    sendStart();
  });

  endCallBtn.addEventListener("click", function () {
    send({ type: "end_call" });
    setCallActive(false);
    setStatus("Ready", "No call is active right now.");
  });

  micBtn.addEventListener("click", function () {
    if (!callActive) { return; }
    if (listening) {
      stopListening();
      micBtn.textContent = "Start listening";
      micBtn.classList.remove("listening");
    } else {
      startListening();
    }
  });

  setupRecognition();
  setStatus("Ready", "No call is active right now.");
  resetBookingPanel();
})();
