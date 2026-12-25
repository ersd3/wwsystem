// Komfort für die Seiten. Ohne JavaScript geht alles weiter über normale Formulare:
// Suchen mit dem Knopf, Hochladen mit dem Knopf, den Pfad zum Lager von Hand eintippen.

// Zeigt den Seiten, dass JavaScript läuft (style.css: .jsonly und .nojs).
document.documentElement.classList.add('js');

// Suche beim Tippen: lädt die Trefferliste nach, ohne die Seite neu zu laden.
(function () {
  var input = document.querySelector('.search input[name="q"]');
  var target = document.getElementById('treffer');
  if (!input || !target || !window.fetch) return;

  var timer = null;
  var latest = 0;

  input.addEventListener('input', function () {
    clearTimeout(timer);
    timer = setTimeout(function () {
      var params = new URLSearchParams(new FormData(input.form)).toString();
      var mine = ++latest;
      fetch('/suche?' + params)
        .then(function (response) {
          return response.ok ? response.text() : Promise.reject(response.status);
        })
        .then(function (html) {
          if (mine !== latest) return; // eine neuere Eingabe ist schon unterwegs
          target.innerHTML = html;
          history.replaceState(null, '', '/?' + params);
        })
        .catch(function () {
          // Bei einem Fehler bleibt die alte Liste stehen; der Knopf "Suchen" geht weiter.
        });
    }, 200);
  });
})();

// Vorschläge auf /neu: Solange einer wartet oder in Arbeit ist (data-pending), die Liste
// alle 3 Sekunden neu laden. Ist keiner mehr offen, hört das Nachladen auf.
(function () {
  if (!window.fetch) return;

  function schedule() {
    var box = document.getElementById('vorschlaege');
    if (!box || !box.hasAttribute('data-pending')) return;
    setTimeout(function () {
      fetch(box.getAttribute('data-poll'))
        .then(function (response) {
          return response.ok ? response.text() : Promise.reject(response.status);
        })
        .then(function (html) {
          var current = document.getElementById('vorschlaege');
          if (current) current.outerHTML = html;
        })
        .catch(function () {
          // Server kurz nicht erreichbar: beim nächsten Mal wieder versuchen.
        })
        .then(schedule);
    }, 3000);
  }

  schedule();
})();

// Vorschlag prüfen: Ein Knopf mit data-fill="<Feld-ID>" schreibt data-value in das Feld
// (Hinweise der KI übernehmen). Wird ein Feld geändert, verschwindet die Herkunft darunter:
// Sie gilt nur für den vorgeschlagenen Wert.
(function () {
  document.addEventListener('click', function (event) {
    var button = event.target.closest ? event.target.closest('[data-fill]') : null;
    if (!button) return;
    var field = document.getElementById(button.getAttribute('data-fill'));
    if (!field) return;
    field.value = button.getAttribute('data-value');
    field.dispatchEvent(new Event('input', { bubbles: true }));
    field.focus();
  });
  document.addEventListener('input', function (event) {
    var next = event.target.nextElementSibling;
    if (next && next.classList.contains('source')) next.hidden = true;
  });
})();

// Gibt es das Bauteil schon? Beim Tippen der Bezeichnung (oder der Aliase) den Hinweis
// darunter nachladen: <div id="vorhanden" data-check="/neu/vorhanden">.
(function () {
  var box = document.getElementById('vorhanden');
  var name = document.getElementById('bezeichnung');
  var aliases = document.getElementById('aliase');
  if (!box || !name || !window.fetch) return;

  var timer = null;
  var latest = 0;

  function check() {
    clearTimeout(timer);
    timer = setTimeout(function () {
      var params = new URLSearchParams();
      params.set('bezeichnung', name.value);
      if (aliases) params.set('aliase', aliases.value);
      if (box.getAttribute('data-eingabe')) params.set('eingabe', box.getAttribute('data-eingabe'));
      var mine = ++latest;
      fetch(box.getAttribute('data-check') + '?' + params.toString())
        .then(function (response) {
          return response.ok ? response.text() : Promise.reject(response.status);
        })
        .then(function (html) {
          if (mine === latest) box.innerHTML = html;
        })
        .catch(function () {
          // Der Hinweis bleibt, wie er ist; beim Anlegen prüft der Server noch einmal.
        });
    }, 300);
  }

  name.addEventListener('input', check);
  if (aliases) aliases.addEventListener('input', check);
})();

// Unterkategorie: nur die der gewählten Kategorie zur Auswahl stellen.
// Der Server liefert alle als <option data-kategorie="..." data-kurz="...">.
(function () {
  var sub = document.getElementById('unterkategorie');
  var cat = document.getElementById('kategorie');
  if (!sub || !cat) return;

  var all = [];
  for (var i = 0; i < sub.options.length; i++) {
    var option = sub.options[i];
    if (!option.value) continue;
    all.push({
      value: option.value,
      kategorie: option.getAttribute('data-kategorie'),
      kurz: option.getAttribute('data-kurz'),
      lang: option.text
    });
  }

  function fill() {
    var chosen = sub.value;
    while (sub.options.length > 1) sub.remove(1); // "– keine –" bleibt stehen
    all.forEach(function (entry) {
      if (cat.value && entry.kategorie !== cat.value) return;
      sub.add(new Option(cat.value ? entry.kurz : entry.lang, entry.value));
    });
    sub.value = chosen;
    if (sub.selectedIndex < 0) sub.value = ''; // gehörte zur vorigen Kategorie
  }

  cat.addEventListener('change', fill);
  fill();
})();

// Rückfrage vor dem Absenden: <form data-confirm="Wirklich löschen?">.
document.addEventListener('submit', function (event) {
  var form = event.target;
  var question = form && form.getAttribute && form.getAttribute('data-confirm');
  if (question && !window.confirm(question)) event.preventDefault();
});

// Hochladen gleich nach der Auswahl der Dateien, mit Fortschrittsbalken:
// <form data-auto-upload> mit einem Dateifeld und einem Block .upload-status.
(function () {
  if (!window.XMLHttpRequest || !window.FormData) return;

  function upload(form, input) {
    var box = form.querySelector('.upload-status');
    var bar = box && box.querySelector('progress');
    var text = box && box.querySelector('.upload-text');
    var chosen = Array.prototype.slice.call(input.files || []);
    var number = chosen.length;
    if (!box || !number) return;

    var label = number === 1 ? '1 Datei' : number + ' Dateien';
    var data = new FormData(form); // vor dem Sperren: gesperrte Felder fehlen sonst
    var request = new XMLHttpRequest();

    function failed(message) {
      input.disabled = false;
      input.value = '';
      bar.value = 0;
      text.textContent = message;
    }

    box.hidden = false;
    input.disabled = true;
    bar.value = 0;
    text.textContent = label + ' · 0 %';

    request.upload.addEventListener('progress', function (event) {
      if (!event.lengthComputable) return;
      var percent = Math.floor((event.loaded / event.total) * 100);
      bar.value = percent;
      text.textContent = percent < 100 ? label + ' · ' + percent + ' %' : 'Wird gespeichert …';
    });
    request.addEventListener('load', function () {
      // Erfolg: Der Server leitet auf die Bauteilseite mit der Meldung "hochgeladen" weiter.
      var landed = (request.responseURL || '').split('?')[0];
      if (request.status === 200 && landed && landed !== form.action.split('?')[0]) {
        window.location.replace(request.responseURL);
        return;
      }
      // Fehler: Die Antwort ist die Bauteilseite mit der Fehlermeldung; ihren Inhalt übernehmen.
      var page = request.response;
      var fresh = page && page.querySelector ? page.querySelector('main') : null;
      var main = document.querySelector('main');
      if (fresh && main) {
        main.innerHTML = fresh.innerHTML;
        window.scrollTo(0, 0);
      } else if (request.status === 403) {
        failed('Der Schreibschutz ist aktiv. Bitte zuerst anmelden.');
      } else {
        failed('Hochladen fehlgeschlagen (Fehler ' + request.status + ').');
      }
    });
    request.addEventListener('error', function () {
      failed('Hochladen fehlgeschlagen. Verbindung zum Server prüfen und noch einmal versuchen.');
    });
    request.addEventListener('abort', function () {
      failed('Hochladen abgebrochen.');
    });

    request.open('POST', form.action);
    request.responseType = 'document';
    if (!input.hasAttribute('data-shrink')) {
      request.send(data);
      return;
    }
    // Fotos von der Kamera: verkleinert und unter dem Namen foto.<Endung> schicken (der
    // Server hängt bei Bedarf eine Nummer an).
    Promise.all(chosen.map(lagerShrink)).then(function (blobs) {
      var small = new FormData();
      blobs.forEach(function (blob) {
        var ext = blob.type === 'image/png' ? 'png' : blob.type === 'image/webp' ? 'webp' : 'jpg';
        small.append(input.name, blob, 'foto.' + ext);
      });
      request.send(small);
    });
  }

  // Auf dem Dokument lauschen: gilt auch, nachdem der Seiteninhalt ersetzt wurde.
  document.addEventListener('change', function (event) {
    var input = event.target;
    if (!input || input.type !== 'file' || !input.form) return;
    if (input.form.hasAttribute('data-auto-upload')) upload(input.form, input);
  });
})();

// Verkleinert ein Foto auf höchstens 1600 Pixel Kantenlänge und speichert es als JPEG neu:
// Das geht schneller und entfernt die Angaben in der Bilddatei (Ort, Gerät). Geht das nicht
// (alter Browser, unbekanntes Format), kommt das Original zurück.
function lagerShrink(file) {
  var EDGE = 1600;
  if (!window.createImageBitmap) return Promise.resolve(file);
  return createImageBitmap(file)
    .then(function (bitmap) {
      var scale = Math.min(1, EDGE / Math.max(bitmap.width, bitmap.height));
      if (scale === 1 && file.type !== 'image/jpeg') return file; // z. B. ein Screenshot
      var canvas = document.createElement('canvas');
      canvas.width = Math.round(bitmap.width * scale);
      canvas.height = Math.round(bitmap.height * scale);
      canvas.getContext('2d').drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      return new Promise(function (resolve) {
        canvas.toBlob(function (blob) { resolve(blob || file); }, 'image/jpeg', 0.85);
      });
    })
    .catch(function () { return file; });
}

// Ein Knopf mit data-pick="<ID>" öffnet das (unsichtbare) Dateifeld mit dieser ID,
// z. B. „Foto aufnehmen“ auf der Bauteilseite.
document.addEventListener('click', function (event) {
  var button = event.target.closest ? event.target.closest('[data-pick]') : null;
  var input = button ? document.getElementById(button.getAttribute('data-pick')) : null;
  if (input) input.click();
});

// Fotos als Eingabe (Seite „Neues Bauteil“): Der Knopf „Foto“ öffnet am Handy die Kamera.
// Die Fotos sammeln sich in einer Ablage (bis zu data-max); „Vorschlag erstellen“ schickt sie
// ab, „+ Foto“ nimmt noch eines dazu. Vor dem Senden werden sie verkleinert: Das geht
// schneller und entfernt die Angaben in der Bilddatei (Ort, Gerät).
(function () {
  var form = document.getElementById('foto-form');
  if (!form || !window.FormData || !window.XMLHttpRequest || !window.URL) return;

  var section = document.getElementById('ergaenzen');
  var input = form.querySelector('input[type="file"]');
  var tray = form.querySelector('.photo-tray');
  var thumbs = form.querySelector('.photo-thumbs');
  var text = form.querySelector('.photo-text');
  var more = form.querySelector('[data-photo-more]');
  var send = form.querySelector('[data-photo-send]');
  var cancel = form.querySelector('[data-photo-cancel]');
  var place = form.querySelector('[data-photo-place]'); // Lagerfach in der Ablage
  var typed = document.getElementById('vorschlag_fach'); // Lagerfach im Textformular
  var MAX = parseInt(form.getAttribute('data-max'), 10) || 4;

  var photos = [];
  var urls = [];
  var busy = false;
  var problem = '';

  function count() {
    return photos.length === 1 ? '1 Foto' : photos.length + ' Fotos';
  }

  function show() {
    var open = photos.length > 0 || !!problem;
    tray.hidden = !open;
    if (section) section.classList.toggle('has-photos', photos.length > 0);
    more.disabled = busy || photos.length >= MAX;
    send.disabled = busy || photos.length === 0;
    cancel.disabled = busy;
    if (busy) return;
    if (problem) text.textContent = problem;
    else text.textContent = count() + (photos.length >= MAX ? ' (mehr gehen nicht)' : '');
  }

  function draw() {
    urls.forEach(function (url) { URL.revokeObjectURL(url); });
    urls = [];
    thumbs.innerHTML = '';
    photos.forEach(function (file, index) {
      var image = new Image();
      var url = URL.createObjectURL(file);
      urls.push(url);
      image.alt = 'Foto ' + (index + 1);
      image.src = url;
      thumbs.appendChild(image);
    });
  }

  function failed(message) {
    busy = false;
    problem = message;
    show();
  }

  function submit() {
    if (busy || !photos.length) return;
    busy = true;
    problem = '';
    show();
    text.textContent = count() + ' · wird vorbereitet …';
    Promise.all(photos.map(lagerShrink)).then(function (blobs) {
      var data = new FormData();
      blobs.forEach(function (blob, index) {
        var ext = blob.type === 'image/png' ? 'png' : blob.type === 'image/webp' ? 'webp' : 'jpg';
        data.append('fotos', blob, 'foto-' + (index + 1) + '.' + ext);
      });
      if (place && place.value.trim()) data.append('lagerfach', place.value);
      var request = new XMLHttpRequest();
      request.upload.addEventListener('progress', function (event) {
        if (!event.lengthComputable) return;
        var percent = Math.floor((event.loaded / event.total) * 100);
        text.textContent = count() + ' · wird gesendet, ' + percent + ' %';
      });
      request.addEventListener('load', function () {
        // Erfolg: Der Server leitet auf „Neues Bauteil“ mit der Meldung zum Vorschlag weiter.
        var landed = (request.responseURL || '').split('?')[0];
        if (request.status === 200 && landed && landed !== form.action.split('?')[0]) {
          window.location.assign(request.responseURL);
          return;
        }
        var page = request.response;
        var notice = page && page.querySelector ? page.querySelector('.notice[role="alert"]') : null;
        if (notice) failed(notice.textContent.trim());
        else if (request.status === 403) failed('Der Schreibschutz ist aktiv. Bitte zuerst anmelden.');
        else failed('Das Senden ist fehlgeschlagen (Fehler ' + request.status + ').');
      });
      request.addEventListener('error', function () {
        failed('Das Senden ist fehlgeschlagen. Verbindung zum Server prüfen und noch einmal versuchen.');
      });
      request.open('POST', form.action);
      request.responseType = 'document';
      request.send(data);
    });
  }

  document.addEventListener('click', function (event) {
    var button = event.target.closest ? event.target.closest('[data-photo-pick]') : null;
    if (button) input.click();
  });
  input.addEventListener('change', function () {
    var added = Array.prototype.slice.call(input.files || []);
    input.value = ''; // dasselbe Feld nimmt das nächste Foto auf
    if (!added.length) return;
    problem = photos.length + added.length > MAX ? 'Höchstens ' + MAX + ' Fotos je Vorschlag.' : '';
    photos = photos.concat(added).slice(0, MAX);
    // Ein schon im Textformular eingetragenes Lagerfach gilt auch für die Fotos.
    if (place && typed && !place.value) place.value = typed.value;
    draw();
    show();
    send.focus();
  });
  more.addEventListener('click', function () {
    problem = '';
    show();
    input.click();
  });
  send.addEventListener('click', submit);
  cancel.addEventListener('click', function () {
    photos = [];
    problem = '';
    draw();
    show();
  });
})();

// Lager-Ordner auswählen: Der Server öffnet am PC das Ordner-Auswahlfenster und
// liefert den Pfad, der dann im Eingabefeld steht. Umgestellt wird erst mit "Übernehmen".
document.addEventListener('click', function (event) {
  var button = event.target.closest ? event.target.closest('[data-pick-folder]') : null;
  if (!button || !window.fetch) return;

  var input = document.getElementById(button.getAttribute('data-target'));
  var status = document.getElementById(button.getAttribute('data-status'));
  var problem = 'Das Auswahlfenster ließ sich nicht öffnen. Bitte den Pfad eintippen.';

  button.disabled = true;
  status.textContent =
    'Das Auswahlfenster ist an diesem PC geöffnet. Falls es nicht zu sehen ist, liegt es hinter dem Browser.';
  fetch(button.getAttribute('data-pick-folder'), { method: 'POST' })
    .then(function (response) {
      return response.json().then(function (data) {
        return { ok: response.ok, data: data };
      });
    })
    .then(function (result) {
      if (!result.ok) {
        status.textContent = result.data.detail || problem;
      } else if (result.data.pfad) {
        input.value = result.data.pfad;
        status.textContent = 'Ordner gewählt. Mit „Übernehmen“ wird er eingestellt.';
      } else {
        status.textContent = 'Kein Ordner ausgewählt.';
      }
    })
    .catch(function () {
      status.textContent = problem;
    })
    .then(function () {
      button.disabled = false;
    });
});
