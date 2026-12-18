<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Meridian Technologies - Employee Portal</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
    <link rel="stylesheet" href="/css/style.css">
</head>
<body class="login-page">
    <div class="login-container">
        <div class="login-card">
            <div class="login-header">
                <div class="logo-icon">M</div>
                <h4>Meridian Technologies</h4>
                <p class="text-muted">Employee Portal Login</p>
            </div>

            <?php if (isset($_GET['error'])): ?>
                <div class="alert alert-danger alert-sm">Invalid username or password.</div>
            <?php endif; ?>

            <form action="/login.php" method="POST">
                <div class="mb-3">
                    <label for="username" class="form-label">Username</label>
                    <input type="text" class="form-control" id="username" name="username" placeholder="Enter your username" required>
                </div>
                <div class="mb-3">
                    <label for="password" class="form-label">Password</label>
                    <input type="password" class="form-control" id="password" name="password" placeholder="Enter your password" required>
                </div>
                <button type="submit" class="btn btn-primary w-100">Sign In</button>
            </form>

            <div class="login-footer">
                <a href="#" class="text-muted">Forgot password?</a>
                <span class="text-muted mx-2">|</span>
                <a href="#" class="text-muted">IT Help Desk</a>
            </div>
        </div>

        <footer class="text-center text-muted mt-4">
            <small>&copy; 2024 Meridian Technologies Inc. All rights reserved.</small>
        </footer>
    </div>
</body>
</html>
