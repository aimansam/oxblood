<?php
session_start();

if (!isset($_SESSION['logged_in']) || !$_SESSION['logged_in']) {
    header('Location: /');
    exit;
}

$name = htmlspecialchars($_SESSION['full_name'] ?? 'Employee');
$role = htmlspecialchars($_SESSION['role'] ?? 'User');
?>
<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Meridian Technologies - Dashboard</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
    <link rel="stylesheet" href="/css/style.css">
</head>
<body>
    <nav class="navbar navbar-expand-lg navbar-dark" style="background-color: #1e3a5f;">
        <div class="container">
            <a class="navbar-brand fw-bold" href="/dashboard.php">
                <span class="logo-icon-sm">M</span>
                Meridian Technologies
            </a>
            <div class="navbar-nav ms-auto">
                <span class="nav-link text-light">Welcome, <?= $name ?></span>
                <a class="nav-link" href="/logout.php">Logout</a>
            </div>
        </div>
    </nav>

    <div class="container py-4">
        <div class="row mb-4">
            <div class="col-12">
                <h4>Employee Dashboard</h4>
                <p class="text-muted">Role: <?= $role ?></p>
            </div>
        </div>

        <div class="row g-4">
            <div class="col-md-4">
                <div class="card">
                    <div class="card-body">
                        <h5 class="card-title">Company Announcements</h5>
                        <ul class="list-unstyled">
                            <li class="mb-2"><small class="text-muted">Nov 12</small><br>Annual holiday party - Dec 20th in the main lobby</li>
                            <li class="mb-2"><small class="text-muted">Nov 8</small><br>Q4 all-hands meeting moved to Friday 3pm</li>
                            <li><small class="text-muted">Oct 30</small><br>New parking garage opens next Monday</li>
                        </ul>
                    </div>
                </div>
            </div>
            <div class="col-md-4">
                <div class="card">
                    <div class="card-body">
                        <h5 class="card-title">Quick Links</h5>
                        <ul class="list-group list-group-flush">
                            <li class="list-group-item"><a href="#">Timesheet Portal</a></li>
                            <li class="list-group-item"><a href="#">Benefits Enrollment</a></li>
                            <li class="list-group-item"><a href="/helpdesk.php">IT Service Desk</a></li>
                            <li class="list-group-item"><a href="/directory.php">Employee Directory</a></li>
                            <li class="list-group-item"><a href="#">Expense Reports</a></li>
                        </ul>
                    </div>
                </div>
            </div>
            <div class="col-md-4">
                <div class="card">
                    <div class="card-body">
                        <h5 class="card-title">Your Profile</h5>
                        <p><strong>Name:</strong> <?= $name ?></p>
                        <p><strong>Role:</strong> <?= $role ?></p>
                        <p><strong>Department:</strong> Engineering</p>
                        <p><strong>Location:</strong> HQ - Floor 4</p>
                    </div>
                </div>
            </div>
        </div>
    </div>

    <footer class="text-center text-muted py-3 mt-4 border-top">
        <small>&copy; 2024 Meridian Technologies Inc. All rights reserved.</small>
    </footer>
</body>
</html>
