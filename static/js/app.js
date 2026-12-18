/* «Конвертик» — интерактив мобильного интерфейса. Без внешних зависимостей. */
(function () {
  "use strict";

  var THEME_KEY = "konvertik-theme";
  var THEME_COLORS = { light: "#f3f6f2", dark: "#0b1210" };

  /* ------------------------------------------------------------------ */
  /* Тема: светлая / тёмная                                              */
  /* ------------------------------------------------------------------ */

  function currentTheme() {
    return document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
  }

  function storedTheme() {
    try {
      var value = window.localStorage.getItem(THEME_KEY);
      return value === "dark" || value === "light" ? value : null;
    } catch (err) {
      return null;
    }
  }

  function applyTheme(theme, persist) {
    var next = theme === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", next);
    if (persist) {
      try {
        window.localStorage.setItem(THEME_KEY, next);
      } catch (err) {
        /* приватный режим — просто не запоминаем */
      }
    }
    var meta = document.getElementById("theme-color-meta");
    if (meta) {
      meta.setAttribute("content", THEME_COLORS[next]);
    }
    document.querySelectorAll("[data-set-theme]").forEach(function (btn) {
      var active = btn.getAttribute("data-set-theme") === next;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    });
  }

  function initTheme() {
    applyTheme(currentTheme(), false);

    document.addEventListener("click", function (event) {
      var toggle = event.target.closest("[data-theme-toggle]");
      if (toggle) {
        applyTheme(currentTheme() === "dark" ? "light" : "dark", true);
        return;
      }
      var option = event.target.closest("[data-set-theme]");
      if (option) {
        var value = option.getAttribute("data-set-theme");
        if (value === "light" || value === "dark") {
          applyTheme(value, true);
        }
      }
    });

    if (window.matchMedia) {
      var media = window.matchMedia("(prefers-color-scheme: dark)");
      var onChange = function (event) {
        if (!storedTheme()) {
          applyTheme(event.matches ? "dark" : "light", false);
        }
      };
      if (typeof media.addEventListener === "function") {
        media.addEventListener("change", onChange);
      } else if (typeof media.addListener === "function") {
        media.addListener(onChange);
      }
    }
  }

  /* ------------------------------------------------------------------ */
  /* Тосты (всплывающие уведомления)                                     */
  /* ------------------------------------------------------------------ */

  var TOAST_ICONS = { success: "✓", error: "!", warning: "!", info: "i" };

  function toastContainer() {
    var container = document.getElementById("toasts");
    if (!container) {
      container = document.createElement("div");
      container.className = "toasts";
      container.id = "toasts";
      container.setAttribute("aria-live", "polite");
      document.body.appendChild(container);
    }
    return container;
  }

  function dismissToast(toast) {
    if (!toast || toast.dataset.hiding === "1") {
      return;
    }
    if (!toast.hasAttribute("data-toast")) {
      /* серверный тост: пометим, чтобы анимация закрытия тоже работала */
    }
    toast.dataset.hiding = "1";
    toast.classList.add("is-hiding");
    window.setTimeout(function () {
      if (toast.parentNode) {
        toast.parentNode.removeChild(toast);
      }
    }, 260);
  }

  function scheduleToast(toast, type) {
    var delay = type === "error" || type === "warning" ? 7000 : 5000;
    window.setTimeout(function () {
      dismissToast(toast);
    }, delay);
  }

  function showToast(message, type) {
    var kind = TOAST_ICONS[type] ? type : "info";
    var toast = document.createElement("div");
    toast.className = "toast toast--" + kind;
    toast.setAttribute("role", "status");
    toast.setAttribute("data-toast", "");

    var icon = document.createElement("span");
    icon.className = "toast__ico";
    icon.setAttribute("aria-hidden", "true");
    icon.textContent = TOAST_ICONS[kind];

    var text = document.createElement("span");
    text.className = "toast__text";
    text.textContent = message;

    var close = document.createElement("button");
    close.type = "button";
    close.className = "toast__close";
    close.setAttribute("data-toast-close", "");
    close.setAttribute("aria-label", "Закрыть уведомление");
    close.textContent = "×";

    toast.appendChild(icon);
    toast.appendChild(text);
    toast.appendChild(close);

    var container = toastContainer();
    container.appendChild(toast);
    scheduleToast(toast, kind);
    return toast;
  }

  window.konvertikToast = showToast;

  function initToasts() {
    var container = toastContainer();
    container.querySelectorAll("[data-toast]").forEach(function (toast) {
      var kind = "info";
      ["success", "error", "warning", "info"].forEach(function (name) {
        if (toast.classList.contains("toast--" + name)) {
          kind = name;
        }
      });
      scheduleToast(toast, kind);
    });

    document.addEventListener("click", function (event) {
      var close = event.target.closest("[data-toast-close]");
      if (close) {
        dismissToast(close.closest(".toast"));
      }
    });
  }

  /* ------------------------------------------------------------------ */
  /* Шторка «Что добавить?»                                              */
  /* ------------------------------------------------------------------ */

  function initSheets() {
    document.addEventListener("click", function (event) {
      var opener = event.target.closest("[data-sheet-open]");
      if (opener) {
        var id = opener.getAttribute("data-sheet-open");
        var dialog = id ? document.getElementById(id) : null;
        if (dialog) {
          if (typeof dialog.showModal === "function") {
            if (!dialog.open) {
              dialog.showModal();
            }
          } else {
            dialog.setAttribute("open", "");
          }
        }
        return;
      }

      var closer = event.target.closest("[data-sheet-close]");
      if (closer) {
        var sheet = closer.closest("dialog");
        if (sheet) {
          if (typeof sheet.close === "function") {
            sheet.close();
          } else {
            sheet.removeAttribute("open");
          }
        }
      }
    });

    /* клик по затемнению вокруг шторки */
    document.querySelectorAll("dialog.sheet").forEach(function (dialog) {
      dialog.addEventListener("click", function (event) {
        if (event.target === dialog) {
          if (typeof dialog.close === "function") {
            dialog.close();
          } else {
            dialog.removeAttribute("open");
          }
        }
      });
    });
  }

  /* ------------------------------------------------------------------ */
  /* Копирование в буфер обмена                                          */
  /* ------------------------------------------------------------------ */

  function legacyCopy(text) {
    var area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "-1000px";
    area.style.left = "-1000px";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    area.setSelectionRange(0, area.value.length);
    var ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (err) {
      ok = false;
    }
    document.body.removeChild(area);
    return ok;
  }

  function copyText(text) {
    if (navigator.clipboard && window.isSecureContext !== false) {
      return navigator.clipboard.writeText(text).then(
        function () {
          return true;
        },
        function () {
          return legacyCopy(text);
        }
      );
    }
    return Promise.resolve(legacyCopy(text));
  }

  function initCopy() {
    document.addEventListener("click", function (event) {
      var button = event.target.closest("[data-copy]");
      if (!button) {
        return;
      }
      var value = button.getAttribute("data-copy") || "";
      var message = button.getAttribute("data-copy-toast") || "Скопировано";
      copyText(value).then(function (ok) {
        if (ok) {
          showToast(message, "success");
        } else {
          showToast("Не удалось скопировать. Выделите текст вручную.", "error");
        }
      });
    });
  }

  /* ------------------------------------------------------------------ */
  /* Поделиться (Web Share API)                                          */
  /* ------------------------------------------------------------------ */

  function initShare() {
    var buttons = document.querySelectorAll("[data-share-text]");
    if (!buttons.length) {
      return;
    }
    var supported = typeof navigator.share === "function";
    buttons.forEach(function (button) {
      if (supported) {
        button.removeAttribute("hidden");
      }
      button.addEventListener("click", function () {
        var text = button.getAttribute("data-share-text") || "";
        var url = button.getAttribute("data-share-url") || window.location.href;
        var title = button.getAttribute("data-share-title") || document.title;
        if (supported) {
          navigator
            .share({ title: title, text: text, url: url })
            .catch(function (err) {
              if (err && err.name === "AbortError") {
                return;
              }
              copyText(text + "\n" + url).then(function (ok) {
                showToast(
                  ok ? "Текст приглашения скопирован" : "Не удалось поделиться",
                  ok ? "success" : "error"
                );
              });
            });
        } else {
          copyText(text + "\n" + url).then(function (ok) {
            showToast(
              ok ? "Текст приглашения скопирован" : "Не удалось скопировать",
              ok ? "success" : "error"
            );
          });
        }
      });
    });
  }

  /* ------------------------------------------------------------------ */
  /* Быстрые даты «Сегодня» / «Вчера»                                    */
  /* ------------------------------------------------------------------ */

  function isoDate(date) {
    var year = date.getFullYear();
    var month = String(date.getMonth() + 1).padStart(2, "0");
    var day = String(date.getDate()).padStart(2, "0");
    return year + "-" + month + "-" + day;
  }

  function shortcutValue(button) {
    var offset = parseInt(button.getAttribute("data-date-shortcut"), 10);
    if (isNaN(offset)) {
      offset = 0;
    }
    var date = new Date();
    date.setHours(12, 0, 0, 0);
    date.setDate(date.getDate() + offset);
    return isoDate(date);
  }

  function syncDateShortcuts(input) {
    if (!input) {
      return;
    }
    var scope = input.closest(".date-row") || document;
    scope.querySelectorAll("[data-date-shortcut]").forEach(function (button) {
      button.classList.toggle("is-active", shortcutValue(button) === input.value);
    });
  }

  function initDateShortcuts() {
    document.querySelectorAll("[data-date-shortcut]").forEach(function (button) {
      button.addEventListener("click", function () {
        var targetId = button.getAttribute("data-date-target");
        var input = targetId ? document.getElementById(targetId) : null;
        if (!input) {
          input = button.closest(".date-row") ? button.closest(".date-row").querySelector('input[type="date"]') : null;
        }
        if (!input) {
          return;
        }
        input.value = shortcutValue(button);
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
        syncDateShortcuts(input);
      });
    });

    document.querySelectorAll('input[type="date"]').forEach(function (input) {
      syncDateShortcuts(input);
      input.addEventListener("change", function () {
        syncDateShortcuts(input);
      });
    });
  }

  /* ------------------------------------------------------------------ */
  /* Выбор эмодзи и цвета                                                */
  /* ------------------------------------------------------------------ */

  function emojiOf(value, fallback) {
    var text = (value || "").trim();
    if (!text) {
      return fallback;
    }
    var chars = Array.from(text);
    return chars[0];
  }

  function refreshEmoji(input) {
    if (!input) {
      return;
    }
    var form = input.closest("form") || document;
    var preview = form.querySelector("[data-emoji-preview]");
    if (preview) {
      preview.textContent = emojiOf(input.value, preview.getAttribute("data-emoji-fallback") || "✉️");
    }
    var current = emojiOf(input.value, "");
    form.querySelectorAll("[data-emoji-set]").forEach(function (button) {
      button.classList.toggle("is-active", button.getAttribute("data-emoji-set") === current);
    });
  }

  function initEmojiPicker() {
    document.querySelectorAll("[data-emoji-set]").forEach(function (button) {
      button.addEventListener("click", function () {
        var emoji = button.getAttribute("data-emoji-set") || "";
        var targetId = button.getAttribute("data-emoji-target");
        var input = targetId ? document.getElementById(targetId) : null;
        if (!input) {
          var scope = button.closest(".form, form") || document;
          input = scope.querySelector(".emoji-input");
        }
        if (!input) {
          return;
        }
        input.value = emoji;
        refreshEmoji(input);
        input.dispatchEvent(new Event("input", { bubbles: true }));
        input.dispatchEvent(new Event("change", { bubbles: true }));
      });
    });

    document.querySelectorAll(".emoji-input").forEach(function (input) {
      refreshEmoji(input);
      input.addEventListener("input", function () {
        refreshEmoji(input);
      });
    });
  }

  function initRadioGroups() {
    function bindGroup(selector, wrapperSelector) {
      document.querySelectorAll(selector).forEach(function (radio) {
        radio.addEventListener("change", function () {
          var group = radio.closest(".cat-grid, .swatches, .form, form") || document;
          group.querySelectorAll(wrapperSelector).forEach(function (wrapper) {
            var own = wrapper.querySelector(selector);
            wrapper.classList.toggle("is-checked", !!(own && own.checked));
          });
        });
      });
    }

    bindGroup(".cat-option input[type='radio']", ".cat-option");
    bindGroup(".swatch input[type='radio']", ".swatch");
  }

  /* ------------------------------------------------------------------ */
  /* Подтверждения и защита от двойной отправки                          */
  /* ------------------------------------------------------------------ */

  function initConfirmForms() {
    document.querySelectorAll("form[data-confirm]").forEach(function (form) {
      form.addEventListener("submit", function (event) {
        var message = form.getAttribute("data-confirm") || "Вы уверены?";
        if (!window.confirm(message)) {
          event.preventDefault();
          event.stopImmediatePropagation();
        }
      });
    });
  }

  function initSubmitOnce() {
    document.querySelectorAll("form[data-submit-once]").forEach(function (form) {
      form.addEventListener("submit", function (event) {
        if (event.defaultPrevented) {
          return;
        }
        if (form.dataset.submitted === "1") {
          event.preventDefault();
          return;
        }
        form.dataset.submitted = "1";

        var buttons = [];
        if (form.id) {
          document.querySelectorAll('[form="' + form.id + '"]').forEach(function (el) {
            buttons.push(el);
          });
        }
        form.querySelectorAll('button[type="submit"], button:not([type]), input[type="submit"]').forEach(function (el) {
          buttons.push(el);
        });

        window.setTimeout(function () {
          buttons.forEach(function (button) {
            if (button.tagName === "BUTTON") {
              button.disabled = true;
            } else {
              button.disabled = true;
            }
            button.classList.add("is-loading");
          });
        }, 0);
      });
    });
  }

  /* ------------------------------------------------------------------ */
  /* Автофокус в подсвеченной карточке                                   */
  /* ------------------------------------------------------------------ */

  function initAutofocus() {
    var containers = document.querySelectorAll("[data-autofocus]");
    if (!containers.length) {
      return;
    }
    var target = null;
    containers.forEach(function (container) {
      if (!target) {
        target = container.querySelector("input:not([type='hidden']):not([type='radio']):not([type='checkbox']), select, textarea");
      }
    });
    if (target && !target.disabled) {
      try {
        target.focus();
        if (typeof target.setSelectionRange === "function" && target.type !== "email" && target.type !== "date") {
          var end = target.value.length;
          target.setSelectionRange(end, end);
        }
      } catch (err) {
        /* игнорируем — фокус не критичен */
      }
    }
  }

  /* ------------------------------------------------------------------ */
  /* Push-уведомления (профиль → «Уведомления»)                          */
  /* ------------------------------------------------------------------ */

  function pushSupported() {
    return (
      "serviceWorker" in navigator &&
      "PushManager" in window &&
      "Notification" in window
    );
  }

  function isIOS() {
    return (
      /iPad|iPhone|iPod/.test(navigator.userAgent) ||
      (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1)
    );
  }

  function isStandalone() {
    return (
      window.navigator.standalone === true ||
      (window.matchMedia && window.matchMedia("(display-mode: standalone)").matches)
    );
  }

  function csrfToken() {
    var input = document.querySelector('input[name="csrfmiddlewaretoken"]');
    if (input && input.value) {
      return input.value;
    }
    var match = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    return match ? decodeURIComponent(match[1]) : "";
  }

  function postJson(url, body) {
    return fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": csrfToken()
      },
      body: JSON.stringify(body)
    }).then(function (response) {
      if (!response.ok) {
        throw new Error("HTTP " + response.status);
      }
      return response;
    });
  }

  function urlBase64ToUint8Array(base64String) {
    var padding = "=".repeat((4 - (base64String.length % 4)) % 4);
    var base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
    var raw = window.atob(base64);
    var output = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i += 1) {
      output[i] = raw.charCodeAt(i);
    }
    return output;
  }

  function subscriptionPayload(subscription) {
    var json = typeof subscription.toJSON === "function" ? subscription.toJSON() : {};
    var keys = json.keys || {};
    return {
      endpoint: subscription.endpoint,
      keys: { p256dh: keys.p256dh || "", auth: keys.auth || "" }
    };
  }

  function requestNotificationPermission() {
    return new Promise(function (resolve) {
      var settled = false;
      function done(value) {
        if (!settled) {
          settled = true;
          resolve(value || Notification.permission);
        }
      }
      try {
        var result = Notification.requestPermission(done);
        if (result && typeof result.then === "function") {
          result.then(done, function () {
            done(Notification.permission);
          });
        }
      } catch (err) {
        done(Notification.permission);
      }
    });
  }

  function initPushNotifications() {
    var root = document.querySelector("[data-push-root]");
    if (!root) {
      return;
    }
    var card = root.querySelector(".push-card") || root;
    var statusEl = root.querySelector("[data-push-status]");
    var hintEl = root.querySelector("[data-push-hint]");
    var toggle = root.querySelector("[data-push-toggle]");
    if (!statusEl || !hintEl || !toggle) {
      return;
    }
    var key = root.getAttribute("data-push-key") || "";
    var subscribeUrl = root.getAttribute("data-push-subscribe-url") || "/push/subscribe/";
    var unsubscribeUrl = root.getAttribute("data-push-unsubscribe-url") || "/push/unsubscribe/";
    var registrationPromise = null;

    function render(state) {
      card.setAttribute("data-push-state", state);
      toggle.hidden = true;
      toggle.disabled = false;
      toggle.classList.remove("is-loading");
      toggle.removeAttribute("data-push-action");

      if (state === "on") {
        statusEl.textContent = "Включены на этом устройстве";
        hintEl.textContent = "Уведомления приходят, даже когда приложение закрыто. Отключить можно здесь же.";
        toggle.textContent = "Отключить уведомления";
        toggle.className = "btn btn-ghost btn-block";
        toggle.setAttribute("data-push-action", "disable");
        toggle.hidden = false;
      } else if (state === "off") {
        statusEl.textContent = "Выключены";
        hintEl.textContent = "Когда кто-то из семьи записывает трату или пополняет конверт, на это устройство придёт уведомление.";
        toggle.textContent = "Включить уведомления";
        toggle.className = "btn btn-primary btn-block";
        toggle.setAttribute("data-push-action", "enable");
        toggle.hidden = false;
      } else if (state === "busy") {
        statusEl.textContent = "Подключаем…";
        toggle.textContent = "Подключаем…";
        toggle.disabled = true;
        toggle.classList.add("is-loading");
        toggle.hidden = false;
      } else if (state === "denied") {
        statusEl.textContent = "Запрещены в настройках браузера";
        hintEl.textContent = "Разрешите уведомления для этого сайта в настройках браузера и обновите страницу.";
      } else if (state === "insecure") {
        statusEl.textContent = "Нужен защищённый адрес (HTTPS)";
        hintEl.textContent = "Браузеры разрешают уведомления только на сайтах с HTTPS. Откройте «Конвертик» по адресу https://… (на localhost уведомления тоже работают).";
      } else if (state === "ios-install") {
        statusEl.textContent = "Сначала добавьте на экран «Домой»";
        hintEl.textContent = "На iPhone и iPad уведомления работают только в приложении: «Поделиться» → «На экран „Домой“», затем откройте «Конвертик» с иконки (iOS 16.4 и новее) и включите уведомления здесь.";
      } else {
        statusEl.textContent = "Браузер не поддерживает уведомления";
        hintEl.textContent = "Попробуйте Chrome на Android или Safari на iPhone (iOS 16.4+) с установкой на экран «Домой».";
      }
    }

    function ensureRegistration() {
      if (!registrationPromise) {
        registrationPromise = navigator.serviceWorker
          .register("/sw.js", { scope: "/" })
          .then(function () {
            return navigator.serviceWorker.ready;
          });
      }
      return registrationPromise;
    }

    function subscribeOn(registration) {
      return registration.pushManager.subscribe({
        userVisibleOnly: true,
        applicationServerKey: urlBase64ToUint8Array(key)
      });
    }

    function enable() {
      render("busy");
      requestNotificationPermission().then(function (permission) {
        if (permission !== "granted") {
          render(permission === "denied" ? "denied" : "off");
          if (permission !== "denied") {
            showToast("Без разрешения на уведомления их не включить.", "warning");
          }
          return null;
        }
        return ensureRegistration()
          .then(function (registration) {
            return registration.pushManager.getSubscription().then(function (existing) {
              if (existing) {
                return existing.unsubscribe().catch(function () {}).then(function () {
                  return subscribeOn(registration);
                });
              }
              return subscribeOn(registration);
            });
          })
          .then(function (subscription) {
            return postJson(subscribeUrl, subscriptionPayload(subscription));
          })
          .then(function () {
            render("on");
            showToast("Уведомления включены", "success");
          })
          .catch(function () {
            render("off");
            showToast("Не удалось включить уведомления. Попробуйте ещё раз.", "error");
          });
      });
    }

    function disable() {
      render("busy");
      ensureRegistration()
        .then(function (registration) {
          return registration.pushManager.getSubscription();
        })
        .then(function (subscription) {
          if (!subscription) {
            return null;
          }
          var endpoint = subscription.endpoint;
          return subscription.unsubscribe().then(function () {
            return postJson(unsubscribeUrl, { endpoint: endpoint }).catch(function () {});
          });
        })
        .then(function () {
          render("off");
          showToast("Уведомления отключены", "success");
        })
        .catch(function () {
          render("on");
          showToast("Не удалось отключить уведомления. Попробуйте ещё раз.", "error");
        });
    }

    toggle.addEventListener("click", function () {
      var action = toggle.getAttribute("data-push-action");
      if (action === "enable") {
        enable();
      } else if (action === "disable") {
        disable();
      }
    });

    if (window.isSecureContext === false) {
      render("insecure");
      return;
    }
    if (isIOS() && !isStandalone()) {
      render("ios-install");
      return;
    }
    if (!key || !pushSupported()) {
      render("unsupported");
      return;
    }
    if (Notification.permission === "denied") {
      render("denied");
      return;
    }

    function sameKey(subscription) {
      try {
        var current = subscription.options && subscription.options.applicationServerKey;
        if (!current) {
          return true;
        }
        var bytes = new Uint8Array(current);
        var wanted = urlBase64ToUint8Array(key);
        if (bytes.length !== wanted.length) {
          return false;
        }
        for (var i = 0; i < bytes.length; i += 1) {
          if (bytes[i] !== wanted[i]) {
            return false;
          }
        }
        return true;
      } catch (err) {
        return true;
      }
    }

    ensureRegistration()
      .then(function (registration) {
        return registration.pushManager.getSubscription().then(function (subscription) {
          if (subscription && sameKey(subscription)) {
            render("on");
            // Тихо обновляем подписку на сервере (например, если базу пересоздавали).
            postJson(subscribeUrl, subscriptionPayload(subscription)).catch(function () {});
            return null;
          }
          if (!subscription) {
            render("off");
            return null;
          }
          // Ключ VAPID на сервере сменился — переподписываемся на новый.
          return subscription
            .unsubscribe()
            .catch(function () {})
            .then(function () {
              return subscribeOn(registration);
            })
            .then(function (fresh) {
              return postJson(subscribeUrl, subscriptionPayload(fresh));
            })
            .then(function () {
              render("on");
            })
            .catch(function () {
              render("off");
            });
        });
      })
      .catch(function () {
        render("unsupported");
      });
  }

  /* ------------------------------------------------------------------ */
  /* Запуск                                                              */
  /* ------------------------------------------------------------------ */

  function init() {
    initTheme();
    initToasts();
    initSheets();
    initCopy();
    initShare();
    initDateShortcuts();
    initEmojiPicker();
    initRadioGroups();
    initConfirmForms();
    initSubmitOnce();
    initAutofocus();
    initPushNotifications();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
