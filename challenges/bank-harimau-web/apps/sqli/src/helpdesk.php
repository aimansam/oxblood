<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Meridian Technologies - IT Service Desk</title>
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
        <div class="mb-4">
            <h4 class="mb-1">IT Service Desk</h4>
            <p class="text-muted mb-0">Support hours and ticket status</p>
        </div>

        <div class="row g-4">
            <div class="col-lg-4">
                <div class="card">
                    <div class="card-header"><h6 class="mb-0">Contact Information</h6></div>
                    <div class="card-body">
                        <p><strong>Email:</strong> support@meridian.tech</p>
                        <p><strong>Phone:</strong> ext. 2200</p>
                        <p><strong>Location:</strong> HQ - Floor 1, Room 105</p>
                        <p class="mb-0"><strong>Hours:</strong> Mon–Fri, 8:00 AM – 6:00 PM</p>
                    </div>
                </div>
            </div>

            <div class="col-lg-8">
                <div class="card">
                    <div class="card-header d-flex justify-content-between align-items-center">
                        <h6 class="mb-0">Recent Tickets</h6>
                        <span class="badge bg-secondary">4 tickets</span>
                    </div>
                    <div class="table-responsive">
                        <table class="table table-hover mb-0">
                            <thead class="table-light">
                                <tr>
                                    <th>ID</th>
                                    <th>Subject</th>
                                    <th>Category</th>
                                    <th>Priority</th>
                                    <th>Status</th>
                                </tr>
                            </thead>
                            <tbody>
                                <tr>
                                    <td class="text-muted">#4820</td>
                                    <td>Printer on Floor 3 not responding</td>
                                    <td><small>Hardware</small></td>
                                    <td><span class="badge bg-warning text-dark">Medium</span></td>
                                    <td><span class="badge bg-primary">Open</span></td>
                                </tr>
                                <tr>
                                    <td class="text-muted">#4818</td>
                                    <td>VPN connection drops every 30 minutes</td>
                                    <td><small>Network</small></td>
                                    <td><span class="badge bg-danger">High</span></td>
                                    <td><span class="badge bg-info text-dark">In Progress</span></td>
                                </tr>
                                <tr>
                                    <td class="text-muted">#4815</td>
                                    <td>Need access to staging environment</td>
                                    <td><small>Access Request</small></td>
                                    <td><span class="badge bg-secondary">Low</span></td>
                                    <td><span class="badge bg-success">Resolved</span></td>
                                </tr>
                                <tr>
                                    <td class="text-muted">#4812</td>
                                    <td>Outlook keeps crashing on startup</td>
                                    <td><small>Software</small></td>
                                    <td><span class="badge bg-warning text-dark">Medium</span></td>
                                    <td><span class="badge bg-primary">Open</span></td>
                                </tr>
                            </tbody>
                        </table>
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
