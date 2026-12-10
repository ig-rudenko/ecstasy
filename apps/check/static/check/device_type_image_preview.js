"use strict";

document.addEventListener("DOMContentLoaded", () => {
    const $ = django.jQuery;
    const selector = ".device-type-image-select:not([name*='__prefix__'])";

    function addPreview(row, url) {
        const image = document.createElement("img");
        image.alt = "";
        image.loading = "lazy";
        image.addEventListener("error", () => image.remove(), { once: true });
        image.src = url;
        row.prepend(image);
    }

    function initialize(root) {
        root.querySelectorAll(selector).forEach((select) => {
            const field = $(select);
            const url = select.getAttribute("data-ajax--url");
            const preview = document.createElement("div");
            preview.className = "device-type-image-preview";
            select.closest(".related-widget-wrapper").after(preview);
            const source = {
                app_label: select.dataset.appLabel,
                model_name: select.dataset.modelName,
                field_name: select.dataset.fieldName,
            };

            function renderOption(item) {
                if (!item.id) return item.text;

                const row = document.createElement("span");
                row.className = "device-type-image-option";
                const label = document.createElement("span");
                label.textContent = item.text;
                row.append(label);

                if (item.image_url) addPreview(row, item.image_url);
                return $(row);
            }

            function updatePreview() {
                preview.replaceChildren();
                const [item] = field.select2("data");
                if (!item?.id) return;

                const option = item.element;
                const imageUrl = item.image_url ?? option?.dataset.imageUrl;
                if (imageUrl) addPreview(preview, imageUrl);

                // Django's related-object popup adds an option with just its ID and label.
                if (option && imageUrl === undefined) {
                    option.dataset.imageUrl = "";
                    $.getJSON(url, { ...source, image_id: item.id }).done(({ results }) => {
                        const previewUrl = results[0]?.image_url;
                        if (previewUrl) {
                            option.dataset.imageUrl = previewUrl;
                            if (select.value === item.id) addPreview(preview, previewUrl);
                        }
                    });
                }
            }

            field.select2({
                width: "100%",
                dropdownCssClass: "device-type-image-results",
                ajax: { data: ({ term, page }) => ({ ...source, term, page }) },
                templateResult: renderOption,
            });
            field.on("change", updatePreview);
            updatePreview();
        });
    }

    initialize(document);
    document.addEventListener("formset:added", (event) => initialize(event.target));
});
