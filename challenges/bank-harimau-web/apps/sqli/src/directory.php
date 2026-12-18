<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Meridian Technologies - Employee Directory</title>
    <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.3/dist/css/bootstrap.min.css" rel="stylesheet">
    <link rel="stylesheet" href="/css/style.css">
</head>
<body>
    <nav class="navbar navbar-expand-lg navbar-dark" style="background-color: #1e3a5f;">
        <div class="container">
            <a class="navbar-brand fw-bold" href="/">
                <span class="logo-icon-sm">M</span>
                Meridian Technologies
            </a>
            <div class="navbar-nav ms-auto">
                <a class="nav-link" href="/">Employee Portal</a>
            </div>
        </div>
    </nav>

    <div class="container py-4">
        <div class="d-flex justify-content-between align-items-center mb-4">
            <div>
                <h4 class="mb-1">Employee Directory</h4>
                <p class="text-muted mb-0">Browse and search company employees</p>
            </div>
        </div>

        <div class="card">
            <div class="table-responsive">
                <table class="table table-hover mb-0">
                    <thead class="table-light">
                        <tr>
                            <th>Name</th>
                            <th>Role</th>
                            <th>Department</th>
                            <th>Email</th>
                            <th>Office</th>
                        </tr>
                    </thead>
                    <tbody>
                        <tr>
                            <td><strong>Sarah Chen</strong></td>
                            <td>Administrator</td>
                            <td>Engineering</td>
                            <td><a href="#">sarah.chen@meridian.tech</a></td>
                            <td>HQ - Floor 4, Room 401</td>
                        </tr>
                        <tr>
                            <td><strong>John Smith</strong></td>
                            <td>Developer</td>
                            <td>Engineering</td>
                            <td><a href="#">john.smith@meridian.tech</a></td>
                            <td>HQ - Floor 4, Room 412</td>
                        </tr>
                        <tr>
                            <td><strong>Maria Wilson</strong></td>
                            <td>Analyst</td>
                            <td>Finance</td>
                            <td><a href="#">maria.wilson@meridian.tech</a></td>
                            <td>HQ - Floor 2, Room 208</td>
                        </tr>
                        <tr>
                            <td><strong>Dev Kumar</strong></td>
                            <td>Intern</td>
                            <td>Engineering</td>
                            <td><a href="#">dev.kumar@meridian.tech</a></td>
                            <td>HQ - Floor 4, Room 415</td>
                        </tr>
                    </tbody>
                </table>
            </div>
        </div>

        <p class="text-muted mt-3 small">Showing 4 of 4 employees. For directory updates, contact HR at <a href="#">hr@meridian.tech</a>.</p>
    </div>

    <footer class="text-center text-muted py-3 mt-4 border-top">
        <small>&copy; 2024 Meridian Technologies Inc. All rights reserved.</small>
    </footer>
</body>
</html>
