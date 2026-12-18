<?php
// Preserve HTTPS scheme when WordPress sits behind the internal Nginx TLS edge.
if (
    isset($_SERVER['HTTP_X_FORWARDED_PROTO'])
    && strtolower((string) $_SERVER['HTTP_X_FORWARDED_PROTO']) === 'https'
) {
    $_SERVER['HTTPS'] = 'on';
    $_SERVER['SERVER_PORT'] = 443;
}
