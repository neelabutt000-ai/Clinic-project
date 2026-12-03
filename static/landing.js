document.addEventListener("DOMContentLoaded", function () {
  var menuToggle = document.querySelector("[data-menu-toggle]");
  var navigation = document.querySelector("#landing-navigation");

  if (menuToggle && navigation) {
    var setMenuOpen = function (isOpen) {
      menuToggle.setAttribute("aria-expanded", String(isOpen));
      menuToggle.setAttribute(
        "aria-label",
        isOpen ? "Close navigation menu" : "Open navigation menu"
      );
      navigation.classList.toggle("lp-nav-open", isOpen);
    };

    menuToggle.addEventListener("click", function () {
      setMenuOpen(menuToggle.getAttribute("aria-expanded") !== "true");
    });

    navigation.querySelectorAll("a").forEach(function (link) {
      link.addEventListener("click", function () {
        navigation.querySelectorAll("details").forEach(function (details) {
          details.open = false;
        });
        setMenuOpen(false);
      });
    });

    document.addEventListener("keydown", function (event) {
      if (event.key !== "Escape") {
        return;
      }

      var openDetails = navigation.querySelectorAll("details[open]");
      openDetails.forEach(function (details) {
        details.open = false;
      });

      if (menuToggle.getAttribute("aria-expanded") === "true") {
        event.preventDefault();
        setMenuOpen(false);
        menuToggle.focus();
      } else if (openDetails.length) {
        event.preventDefault();
        openDetails[0].querySelector("summary").focus();
      }
    });

    document.addEventListener("click", function (event) {
      if (!(event.target instanceof Node)) {
        return;
      }

      navigation.querySelectorAll("details[open]").forEach(function (details) {
        if (!details.contains(event.target)) {
          details.open = false;
        }
      });

      if (
        menuToggle.getAttribute("aria-expanded") === "true"
        && !navigation.contains(event.target)
        && !menuToggle.contains(event.target)
      ) {
        setMenuOpen(false);
      }
    });

    window.addEventListener("resize", function () {
      if (window.innerWidth > 860) {
        setMenuOpen(false);
      }
    });
  }

  var contactForm = document.querySelector("[data-contact-form]");
  if (contactForm) {
    var contactButton = contactForm.querySelector("[data-contact-submit]");
    var contactStatus = contactForm.querySelector("[data-contact-status]");
    if (contactButton && contactStatus) {
      contactButton.disabled = false;
      contactForm.addEventListener("submit", function () {
        contactButton.disabled = true;
        contactStatus.textContent = "Saving your message...";
      });
    }
  }

  document
    .querySelectorAll(".lp-hero-visual img, .lp-about-image img, .lp-doctor-image img, .lp-service-photo")
    .forEach(function (image) {
      image.addEventListener("error", function () {
        image.hidden = true;
        var frame = image.closest(".lp-hero-visual, .lp-about-image, .lp-doctor-image, .lp-service-card");
        if (frame) {
          frame.classList.add("lp-image-fallback");
        }
      }, { once: true });
    });

  var prefersReducedMotion = window.matchMedia
    && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if ("IntersectionObserver" in window && !prefersReducedMotion) {
    var revealObserver = new IntersectionObserver(function (entries, observer) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) {
          var element = entry.target;
          element.classList.add("lp-scroll-reveal");
          window.requestAnimationFrame(function () {
            element.classList.add("lp-scroll-visible");
          });
          observer.unobserve(entry.target);
        }
      });
    }, { threshold: 0.12, rootMargin: "0px 0px -24px 0px" });

    document
      .querySelectorAll(
        ".lp-benefit-card, .lp-service-card, .lp-about-image, .lp-about-copy, .lp-doctor-card, .lp-testimonial-card"
      )
      .forEach(function (element, index) {
        element.style.setProperty("--lp-reveal-delay", (index % 3) * 70 + "ms");
        revealObserver.observe(element);
      });
  }
});
