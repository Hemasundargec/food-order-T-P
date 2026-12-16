document.addEventListener("DOMContentLoaded", () => {
    const csrfMeta = document.querySelector('meta[name="csrf-token"]');
    const csrfToken = csrfMeta ? csrfMeta.getAttribute("content") : "";

    // 1. Mobile navigation toggle
    const navToggle = document.getElementById("navToggle");
    const navLinks = document.getElementById("navLinks");
    if (navToggle && navLinks) {
        navToggle.addEventListener("click", () => {
            navLinks.classList.toggle("open");
        });
    }

    // 2. Toast helper
    const toastEl = document.getElementById("toast");
    let toastTimer = null;
    function showToast(message) {
        if (!toastEl) return;
        toastEl.textContent = message;
        toastEl.classList.add("show");
        clearTimeout(toastTimer);
        toastTimer = setTimeout(() => {
            toastEl.classList.remove("show");
        }, 2600);
    }

    // 3. Client-side confirm password validation on registration
    const registerForm = document.getElementById("registerForm");
    if (registerForm) {
        registerForm.addEventListener("submit", (event) => {
            const password = registerForm.querySelector("#password").value;
            const confirm = registerForm.querySelector("#confirm_password").value;
            if (password !== confirm) {
                event.preventDefault();
                alert("Password and Confirm Password must match.");
            }
        });
    }

    // 4. Instant client-side card filter alongside server search
    const liveSearchInput = document.getElementById("liveSearchInput");
    const searchableCards = document.querySelectorAll(".searchable-card");
    if (liveSearchInput && searchableCards.length > 0) {
        liveSearchInput.addEventListener("input", () => {
            const term = liveSearchInput.value.trim().toLowerCase();
            searchableCards.forEach((card) => {
                const haystack = card.dataset.search || "";
                card.style.display = !term || haystack.includes(term) ? "" : "none";
            });
        });
    }

    // 5. AJAX Add-to-Cart with fallback to standard POST
    document.querySelectorAll(".add-cart-form").forEach((form) => {
        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            const formData = new FormData(form);
            try {
                const response = await fetch(form.action, {
                    method: "POST",
                    headers: {
                        "X-Requested-With": "XMLHttpRequest",
                        "X-CSRFToken": csrfToken,
                        "Accept": "application/json",
                    },
                    body: formData,
                });
                const data = await response.json();
                if (data.success) {
                    const badge = document.getElementById("navCartCount");
                    if (badge) badge.textContent = data.cart_count;
                    showToast(data.message);
                } else {
                    showToast(data.message || "Could not add item to cart.");
                }
            } catch (_err) {
                form.submit();
            }
        });
    });

    // 6. Cart +/- quantity controls & AJAX update
    function refreshCartTotals(data) {
        const navBadge = document.getElementById("navCartCount");
        const totalCountEl = document.getElementById("cartTotalCount");
        const summaryCountEl = document.getElementById("summaryCount");
        const grandTotalEl = document.getElementById("cartGrandTotal");

        if (navBadge) navBadge.textContent = data.total_count;
        if (totalCountEl) totalCountEl.textContent = data.total_count;
        if (summaryCountEl) summaryCountEl.textContent = data.total_count;
        if (grandTotalEl) grandTotalEl.textContent = `$${Number(data.total_amount).toFixed(2)}`;
    }

    async function submitQtyForm(form) {
        const row = form.closest(".cart-row");
        const cartId = row ? row.dataset.cartId : null;
        const formData = new FormData(form);

        try {
            const response = await fetch(form.action, {
                method: "POST",
                headers: {
                    "X-Requested-With": "XMLHttpRequest",
                    "X-CSRFToken": csrfToken,
                    "Accept": "application/json",
                },
                body: formData,
            });
            const data = await response.json();
            if (!data.success) {
                showToast(data.message || "Update failed.");
                return;
            }

            if (data.removed && row) {
                row.remove();
            } else if (cartId) {
                const subEl = document.getElementById(`subtotal-${cartId}`);
                if (subEl) subEl.textContent = `$${Number(data.item_subtotal).toFixed(2)}`;
            }

            refreshCartTotals(data);
            showToast(data.message);
            if (data.total_count === 0) {
                window.location.reload();
            }
        } catch (_err) {
            form.submit();
        }
    }

    document.querySelectorAll(".qty-form").forEach((form) => {
        const input = form.querySelector(".js-qty-value");
        const decBtn = form.querySelector(".js-qty-dec");
        const incBtn = form.querySelector(".js-qty-inc");

        if (decBtn && input) {
            decBtn.addEventListener("click", () => {
                const current = parseInt(input.value, 10) || 1;
                if (current > 1) {
                    input.value = current - 1;
                    submitQtyForm(form);
                }
            });
        }

        if (incBtn && input) {
            incBtn.addEventListener("click", () => {
                const current = parseInt(input.value, 10) || 1;
                if (current < 50) {
                    input.value = current + 1;
                    submitQtyForm(form);
                }
            });
        }

        form.addEventListener("submit", (event) => {
            event.preventDefault();
            submitQtyForm(form);
        });
    });

    // 7. AJAX Remove item from cart
    document.querySelectorAll(".remove-form").forEach((form) => {
        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            const row = form.closest(".cart-row");
            const formData = new FormData(form);
            try {
                const response = await fetch(form.action, {
                    method: "POST",
                    headers: {
                        "X-Requested-With": "XMLHttpRequest",
                        "X-CSRFToken": csrfToken,
                        "Accept": "application/json",
                    },
                    body: formData,
                });
                const data = await response.json();
                if (data.success) {
                    if (row) row.remove();
                    refreshCartTotals(data);
                    showToast(data.message);
                    if (data.total_count === 0) {
                        window.location.reload();
                    }
                } else {
                    showToast(data.message || "Could not remove item.");
                }
            } catch (_err) {
                form.submit();
            }
        });
    });

    // 8. Delete confirmation dialog for admin actions
    document.querySelectorAll(".js-confirm-delete").forEach((form) => {
        form.addEventListener("submit", (event) => {
            const message = form.dataset.confirm || "Are you sure you want to delete this item?";
            if (!window.confirm(message)) {
                event.preventDefault();
            }
        });
    });
});
