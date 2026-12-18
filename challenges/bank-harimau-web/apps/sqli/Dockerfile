FROM php:8.2-apache

RUN docker-php-ext-install mysqli

COPY apache.conf /etc/apache2/sites-available/000-default.conf
COPY src/ /var/www/html/
COPY init.sql /var/www/html/init.sql

EXPOSE 80
