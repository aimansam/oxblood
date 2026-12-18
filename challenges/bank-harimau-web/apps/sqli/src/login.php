<?php
session_start();

if ($_SERVER['REQUEST_METHOD'] !== 'POST') {
    header('Location: /');
    exit;
}

$username = $_POST['username'] ?? '';
$password = $_POST['password'] ?? '';

$host = getenv('DB_HOST') ?: 'sqli-db';
$user = getenv('DB_USER') ?: 'sqli';
$pass = getenv('DB_PASSWORD') ?: '';
$name = getenv('DB_NAME') ?: 'meridian';

$conn = new mysqli($host, $user, $pass, $name);
if ($conn->connect_error) {
    die('Database connection failed');
}

$query = "SELECT * FROM employees WHERE username = '$username' AND password = '$password'";

try {
    $result = $conn->query($query);
} catch (mysqli_sql_exception $e) {
    $result = false;
}

if ($result && $result->num_rows > 0) {
    $row = $result->fetch_assoc();
    $_SESSION['logged_in'] = true;
    $_SESSION['full_name'] = $row['full_name'];
    $_SESSION['role'] = $row['role'];
    header('Location: /dashboard.php');
} else {
    header('Location: /?error=1');
}

$conn->close();
exit;
