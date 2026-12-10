(function () {
  "use strict";

  // Short-lived deletion token kept strictly in JS memory only.
  let deletionToken = null;

  const authorizeForm = document.getElementById("authorize-form");
  const confirmForm = document.getElementById("confirm-form");
  const statusBanner = document.getElementById("status-banner");
  const mobileInput = document.getElementById("mobile");
  const passwordInput = document.getElementById("password");
  const authorizeBtn = document.getElementById("authorize-btn");
  const ackCheckbox = document.getElementById("ack-checkbox");
  const confirmBtn = document.getElementById("confirm-btn");
  const cancelBtn = document.getElementById("cancel-btn");

  function showBanner(type, message) {
    statusBanner.className = "alert " + (type === "success" ? "alert-success" : "alert-error");
    statusBanner.textContent = message;
    statusBanner.classList.remove("hidden");
  }

  function clearBanner() {
    statusBanner.className = "alert hidden";
    statusBanner.textContent = "";
  }

  function resetToStep1() {
    deletionToken = null;
    ackCheckbox.checked = false;
    confirmBtn.disabled = true;
    passwordInput.value = "";
    confirmForm.classList.add("hidden");
    authorizeForm.classList.remove("hidden");
  }

  ackCheckbox.addEventListener("change", function () {
    confirmBtn.disabled = !ackCheckbox.checked;
  });

  cancelBtn.addEventListener("click", function () {
    clearBanner();
    resetToStep1();
  });

  authorizeForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    clearBanner();

    const mobile = mobileInput.value.trim();
    const password = passwordInput.value;
    if (!mobile || !password) {
      showBanner("error", "Please enter both your mobile number and password.");
      return;
    }

    authorizeBtn.disabled = true;
    try {
      const res = await fetch("/api/v1/public/account-deletion/authorize", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ mobile: mobile, password: password })
      });
      const data = await res.json().catch(function () { return {}; });
      passwordInput.value = "";

      if (!res.ok) {
        showBanner("error", data.detail || "Unable to verify your credentials.");
        return;
      }

      deletionToken = data.deletion_token || null;
      if (!deletionToken) {
        showBanner("error", "Authorization failed. Please try again.");
        return;
      }

      authorizeForm.classList.add("hidden");
      confirmForm.classList.remove("hidden");
    } catch (err) {
      passwordInput.value = "";
      showBanner("error", "Network error. Please try again.");
    } finally {
      authorizeBtn.disabled = false;
    }
  });

  confirmForm.addEventListener("submit", async function (event) {
    event.preventDefault();
    clearBanner();

    if (!ackCheckbox.checked || !deletionToken) {
      showBanner("error", "Please confirm that you understand this action is permanent.");
      return;
    }

    confirmBtn.disabled = true;
    cancelBtn.disabled = true;
    try {
      const res = await fetch("/api/v1/public/account-deletion/confirm", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          deletion_token: deletionToken,
          acknowledged: true
        })
      });
      const data = await res.json().catch(function () { return {}; });
      deletionToken = null;

      if (!res.ok) {
        showBanner("error", data.detail || "Unable to complete account deletion.");
        resetToStep1();
        return;
      }

      confirmForm.classList.add("hidden");
      authorizeForm.classList.add("hidden");
      showBanner(
        "success",
        data.message || "Your account deletion request has been processed."
      );
    } catch (err) {
      deletionToken = null;
      showBanner("error", "Network error. Please try again.");
      resetToStep1();
    } finally {
      cancelBtn.disabled = false;
    }
  });
})();
