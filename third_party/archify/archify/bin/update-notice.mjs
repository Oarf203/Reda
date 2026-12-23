// Modified in the local Archify Core extraction: only browser cleanup constants retained.
export const UPDATE_NOTICE_ATTRIBUTE = 'data-archify-update-notice';
export const REMOVE_UPDATE_NOTICE_SCRIPT = `for (var archifyUpdateNotice; (archifyUpdateNotice = document.querySelector('[${UPDATE_NOTICE_ATTRIBUTE}],[data-archify-update-notice-style]'));) archifyUpdateNotice.remove();`;
