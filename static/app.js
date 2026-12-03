document.addEventListener("DOMContentLoaded", function () {
  document.querySelectorAll("[data-print]").forEach(function (button) {
    button.addEventListener("click", function () {
      window.print();
    });
  });

  var accountRole = document.querySelector("#account-role");
  var patientFields = document.querySelector("[data-patient-fields]");
  if (accountRole && patientFields) {
    var patientInputs = patientFields.querySelectorAll("input");
    var updatePatientFields = function () {
      var isPatient = accountRole.value === "patient";
      patientFields.hidden = !isPatient;
      patientInputs.forEach(function (input) {
        input.required = isPatient && input.name === "phone";
      });
    };
    accountRole.addEventListener("change", updatePatientFields);
    updatePatientFields();
  }

  document.querySelectorAll("[data-clinical-record-form]").forEach(function (form) {
    var recordType = form.querySelector("[data-record-type]");
    var followUpDate = form.querySelector("[data-follow-up-date]");
    if (!recordType || !followUpDate) {
      return;
    }

    var updateFollowUpRequirement = function () {
      followUpDate.required = recordType.value === "follow_up";
    };
    recordType.addEventListener("change", updateFollowUpRequirement);
    updateFollowUpRequirement();
  });

  document.querySelectorAll(".password-toggle").forEach(function (toggle) {
    toggle.addEventListener("click", function () {
      var field = toggle.closest(".password-field");
      var input = field && field.querySelector("input");
      if (!input) {
        return;
      }

      var showPassword = input.type === "password";
      input.type = showPassword ? "text" : "password";
      toggle.textContent = showPassword ? "Hide" : "Show";
      toggle.setAttribute("aria-label", showPassword ? "Hide password" : "Show password");
      toggle.setAttribute("aria-pressed", String(showPassword));
      input.focus();
    });
  });

  document.querySelectorAll('form[method="post"], form[data-submit-once]').forEach(function (form) {
    form.addEventListener("submit", function (event) {
      if (form.dataset.submitting === "true") {
        event.preventDefault();
        return;
      }
      if (!form.reportValidity()) {
        event.preventDefault();
        return;
      }

      form.dataset.submitting = "true";
      form.setAttribute("aria-busy", "true");
      form.querySelectorAll('button[type="submit"], input[type="submit"]').forEach(function (button) {
        button.disabled = true;
        if (button.tagName === "BUTTON") {
          button.textContent = "Please wait...";
        } else {
          button.value = "Please wait...";
        }
      });
    });
  });

  document.addEventListener("error", function (event) {
    var image = event.target;
    if (!(image instanceof HTMLImageElement)) {
      return;
    }

    image.hidden = true;
    var frame = image.closest(
      ".hero-image-frame, .directory-hero-photo, .featured-doctor-image, .doctor-photo-wrap"
    );
    if (frame) {
      frame.classList.add("image-fallback");
    }
  }, true);
});
