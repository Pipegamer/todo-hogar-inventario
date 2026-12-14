(function () {
  var root = document.documentElement;
  var saved = localStorage.getItem("todohogar-theme") || "light";
  root.setAttribute("data-theme", saved);

  function updateThemeButton(btn, theme) {
    if (!btn) return;
    btn.textContent = theme === "dark" ? "Modo Claro" : "Modo Oscuro";
  }

  function initLiveStockWidgets() {
    document.querySelectorAll("[data-live-stock-form]").forEach(function (form) {
      var sucFieldName = form.getAttribute("data-sucursal-field") || "sucursal";
      var prodFieldName = form.getAttribute("data-producto-field") || "producto";
      var sucSelect = form.querySelector('[name="' + sucFieldName + '"]');
      var prodSelect = form.querySelector('[name="' + prodFieldName + '"]');
      var output = form.querySelector("[data-live-stock-output]");
      if (!sucSelect || !prodSelect || !output) return;

      function refreshStock() {
        var sId = sucSelect.value;
        var pId = prodSelect.value;
        if (!sId || !pId) {
          output.textContent = "Selecciona sucursal y producto para consultar stock en vivo.";
          output.className = "live-stock-pill is-neutral";
          return;
        }
        fetch("/api/stock/?sucursal_id=" + encodeURIComponent(sId) + "&producto_id=" + encodeURIComponent(pId), {
          headers: { "X-Requested-With": "XMLHttpRequest" }
        })
          .then(function (r) { return r.json(); })
          .then(function (data) {
            if (data.inventario && data.inventario.length > 0) {
              var item = data.inventario[0];
              output.textContent =
                "Stock disponible en " + item.sucursal + ": " + item.stock_fisico +
                " uds (mínimo: " + item.stock_minimo + " · ubicación: " + item.ubicacion + ")";
              output.className = item.critico ? "live-stock-pill is-danger" : "live-stock-pill is-ok";
            } else {
              output.textContent = "Sin stock inicial registrado en esta sucursal (0 unidades).";
              output.className = "live-stock-pill is-danger";
            }
          })
          .catch(function () {
            output.textContent = "No fue posible consultar el stock en este momento.";
            output.className = "live-stock-pill is-neutral";
          });
      }

      sucSelect.addEventListener("change", refreshStock);
      prodSelect.addEventListener("change", refreshStock);
      refreshStock();
    });
  }

  document.addEventListener("DOMContentLoaded", function () {
    var themeBtn = document.getElementById("themeToggle");
    updateThemeButton(themeBtn, root.getAttribute("data-theme"));

    if (themeBtn) {
      themeBtn.addEventListener("click", function () {
        var next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
        root.setAttribute("data-theme", next);
        localStorage.setItem("todohogar-theme", next);
        updateThemeButton(themeBtn, next);
        window.dispatchEvent(new CustomEvent("todohogar:themechange", { detail: { theme: next } }));
      });
    }

    var menuBtn = document.getElementById("menuToggle");
    var sidebar = document.getElementById("appSidebar");
    if (menuBtn && sidebar) {
      menuBtn.addEventListener("click", function () {
        sidebar.classList.toggle("is-open");
      });
    }

    document.querySelectorAll(".alert-close").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var alertEl = btn.closest(".alert");
        if (alertEl) alertEl.remove();
      });
    });

    document.querySelectorAll("[data-toggle-password]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var targetId = btn.getAttribute("data-toggle-password");
        var input = document.getElementById(targetId);
        if (!input) return;
        var isHidden = input.type === "password";
        input.type = isHidden ? "text" : "password";
        btn.setAttribute("aria-pressed", isHidden ? "true" : "false");
        btn.setAttribute("title", isHidden ? "Ocultar contraseña" : "Mostrar contraseña");
      });
    });

    document.querySelectorAll("form[data-confirm]").forEach(function (form) {
      form.addEventListener("submit", function (e) {
        var msg = form.getAttribute("data-confirm");
        if (msg && !window.confirm(msg)) {
          e.preventDefault();
        }
      });
    });

    document.querySelectorAll("[data-print-page]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        window.print();
      });
    });


    document.querySelectorAll("select[data-auto-submit], input[type='checkbox'][data-auto-submit]").forEach(function (el) {
      el.addEventListener("change", function () {
        if (el.form) el.form.submit();
      });
    });

    initLiveStockWidgets();
  });
})();