import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import '../config/app_config.dart';
import '../models/customer_points_models.dart';
import 'customer_session_manager.dart';
import 'session_revocation_handler.dart';

class CustomerApiException implements Exception {
  const CustomerApiException(this.message, {this.statusCode});

  final String message;
  final int? statusCode;

  @override
  String toString() => 'CustomerApiException: $message';
}

class CustomerAuthResponse {
  const CustomerAuthResponse({required this.accessToken, required this.user});

  final String accessToken;
  final CustomerUser user;

  factory CustomerAuthResponse.fromJson(Map<String, dynamic> json) {
    final rawUser = json['user'];
    if (json['access_token'] is! String || rawUser is! Map<String, dynamic>) {
      throw const FormatException('Customer auth response is invalid');
    }

    return CustomerAuthResponse(
      accessToken: json['access_token'] as String,
      user: CustomerUser.fromJson(rawUser),
    );
  }
}

class CustomerAccountDeleteResponse {
  const CustomerAccountDeleteResponse({
    required this.action,
    required this.message,
  });

  final String action;
  final String message;

  factory CustomerAccountDeleteResponse.fromJson(Map<String, dynamic> json) {
    final rawAction = json['action'];
    final rawMessage = json['message'];
    if (rawAction is! String ||
        (rawAction != 'deleted' && rawAction != 'anonymized') ||
        rawMessage is! String) {
      throw const FormatException(
        'Customer account delete response is invalid',
      );
    }

    return CustomerAccountDeleteResponse(
      action: rawAction,
      message: rawMessage,
    );
  }
}

class CustomerApi {
  CustomerApi({
    http.Client? client,
    String? baseUrl,
    CustomerSessionManager? sessionManager,
  })  : _client = client ?? http.Client(),
        _baseUrl =
            (baseUrl ?? AppConfig.baseUrl).replaceAll(RegExp(r'/+$'), ''),
        _sessionManager = sessionManager ?? CustomerSessionManager.instance;

  final http.Client _client;
  final String _baseUrl;
  final CustomerSessionManager _sessionManager;

  Future<CustomerAuthResponse> login({
    required String mobile,
    required String password,
  }) async {
    final cleanMobile = mobile.trim();
    if (cleanMobile.isEmpty || password.isEmpty) {
      throw const CustomerApiException(
        'Mobile number and password are required',
      );
    }

    http.Response response;
    try {
      response = await _client
          .post(
            Uri.parse('$_baseUrl/api/v1/auth/customer/login'),
            headers: const {
              'Accept': 'application/json',
              'Content-Type': 'application/json',
            },
            body: jsonEncode({'mobile': cleanMobile, 'password': password}),
          )
          .timeout(const Duration(seconds: 15));
    } on TimeoutException {
      throw const CustomerApiException(
        'Connection timed out. Please check your network.',
      );
    } on http.ClientException catch (error) {
      throw CustomerApiException('Network error: ${error.message}');
    }

    if (response.statusCode < 200 || response.statusCode >= 300) {
      var message = 'Login failed';
      try {
        final body = jsonDecode(response.body);
        if (body is Map<String, dynamic> && body['detail'] is String) {
          message = body['detail'] as String;
        }
      } on FormatException {
        // Keep status-based message
      }
      _throwCustomerException(message, response.statusCode);
    }

    try {
      final body = jsonDecode(response.body);
      if (body is! Map<String, dynamic>) {
        throw const FormatException('Expected JSON object');
      }
      return CustomerAuthResponse.fromJson(body);
    } on FormatException {
      throw CustomerApiException(
        'Invalid response received from server',
        statusCode: response.statusCode,
      );
    }
  }

  Future<CustomerAuthResponse> register({
    required String name,
    required String mobile,
    required String password,
    String? state,
    String? city,
    String? segment,
  }) async {
    final cleanName = name.trim();
    final cleanMobile = mobile.trim();

    if (cleanName.isEmpty) {
      throw const CustomerApiException('Full name is required');
    }
    if (cleanMobile.isEmpty) {
      throw const CustomerApiException('Mobile number is required');
    }
    if (password.isEmpty) {
      throw const CustomerApiException('Password is required');
    }
    if (password.length < 6) {
      throw const CustomerApiException(
        'Password must be at least 6 characters long',
      );
    }

    http.Response response;
    try {
      response = await _client
          .post(
            Uri.parse('$_baseUrl/api/v1/auth/customer/register'),
            headers: const {
              'Accept': 'application/json',
              'Content-Type': 'application/json',
            },
            body: jsonEncode({
              'name': cleanName,
              'mobile': cleanMobile,
              'password': password,
              'state': state,
              'city': city,
              'segment': segment,
            }),
          )
          .timeout(const Duration(seconds: 15));
    } on TimeoutException {
      throw const CustomerApiException(
        'Connection timed out. Please check your network.',
      );
    } on http.ClientException catch (error) {
      throw CustomerApiException('Network error: ${error.message}');
    }

    if (response.statusCode < 200 || response.statusCode >= 300) {
      var message = 'Account creation failed';
      try {
        final body = jsonDecode(response.body);
        if (body is Map<String, dynamic> && body['detail'] is String) {
          message = body['detail'] as String;
        }
      } on FormatException {
        // Keep status-based message
      }
      _throwCustomerException(message, response.statusCode);
    }

    try {
      final body = jsonDecode(response.body);
      if (body is! Map<String, dynamic>) {
        throw const FormatException('Expected JSON object');
      }
      return CustomerAuthResponse.fromJson(body);
    } on FormatException {
      throw CustomerApiException(
        'Invalid response received from server',
        statusCode: response.statusCode,
      );
    }
  }

  Future<CustomerUser> getMe({String? token}) async {
    final effectiveToken = token ?? await _sessionManager.getToken();
    if (effectiveToken == null || effectiveToken.isEmpty) {
      throw const CustomerApiException(
        'Not authenticated: no bearer token available',
        statusCode: 401,
      );
    }

    http.Response response;
    try {
      response = await _client.get(
        Uri.parse('$_baseUrl/api/v1/auth/customer/me'),
        headers: {
          'Accept': 'application/json',
          'Authorization': 'Bearer $effectiveToken',
        },
      ).timeout(const Duration(seconds: 15));
    } on TimeoutException {
      throw const CustomerApiException(
        'Connection timed out. Please check your network.',
      );
    } on http.ClientException catch (error) {
      throw CustomerApiException('Network error: ${error.message}');
    }

    if (response.statusCode < 200 || response.statusCode >= 300) {
      var message = 'Failed to fetch customer profile';
      try {
        final body = jsonDecode(response.body);
        if (body is Map<String, dynamic> && body['detail'] is String) {
          message = body['detail'] as String;
        }
      } on FormatException {
        // fallback
      }
      _throwCustomerException(message, response.statusCode);
    }

    try {
      final body = jsonDecode(response.body);
      if (body is! Map<String, dynamic>) {
        throw const FormatException('Expected JSON object');
      }
      return CustomerUser.fromJson(body);
    } on FormatException {
      throw CustomerApiException(
        'Invalid response received from server',
        statusCode: response.statusCode,
      );
    }
  }

  Future<CustomerBalance> getBalance({String? token}) async {
    final effectiveToken = token ?? await _sessionManager.getToken();
    if (effectiveToken == null || effectiveToken.isEmpty) {
      throw const CustomerApiException(
        'Not authenticated: no bearer token available',
        statusCode: 401,
      );
    }

    http.Response response;
    try {
      response = await _client.get(
        Uri.parse('$_baseUrl/api/v1/customer/balance'),
        headers: {
          'Accept': 'application/json',
          'Authorization': 'Bearer $effectiveToken',
        },
      ).timeout(const Duration(seconds: 15));
    } on TimeoutException {
      throw const CustomerApiException(
        'Connection timed out. Please check your network.',
      );
    } on http.ClientException catch (error) {
      throw CustomerApiException('Network error: ${error.message}');
    }

    if (response.statusCode < 200 || response.statusCode >= 300) {
      var message = 'Failed to fetch customer balance';
      try {
        final body = jsonDecode(response.body);
        if (body is Map<String, dynamic> && body['detail'] is String) {
          message = body['detail'] as String;
        }
      } on FormatException {
        // fallback
      }
      _throwCustomerException(message, response.statusCode);
    }

    try {
      final body = jsonDecode(response.body);
      if (body is! Map<String, dynamic>) {
        throw const FormatException('Expected JSON object');
      }
      return CustomerBalance.fromJson(body);
    } on FormatException {
      throw CustomerApiException(
        'Invalid response received from server',
        statusCode: response.statusCode,
      );
    }
  }

  Future<CustomerPointsHistoryResponse> getPointsHistory({
    int page = 1,
    int pageSize = 20,
    String? token,
  }) async {
    final effectiveToken = token ?? await _sessionManager.getToken();
    if (effectiveToken == null || effectiveToken.isEmpty) {
      throw const CustomerApiException(
        'Not authenticated: no bearer token available',
        statusCode: 401,
      );
    }

    http.Response response;
    try {
      response = await _client.get(
        Uri.parse(
          '$_baseUrl/api/v1/customer/points-history?page=$page&page_size=$pageSize',
        ),
        headers: {
          'Accept': 'application/json',
          'Authorization': 'Bearer $effectiveToken',
        },
      ).timeout(const Duration(seconds: 15));
    } on TimeoutException {
      throw const CustomerApiException(
        'Connection timed out. Please check your network.',
      );
    } on http.ClientException catch (error) {
      throw CustomerApiException('Network error: ${error.message}');
    }

    if (response.statusCode < 200 || response.statusCode >= 300) {
      var message = 'Failed to fetch customer points history';
      try {
        final body = jsonDecode(response.body);
        if (body is Map<String, dynamic> && body['detail'] is String) {
          message = body['detail'] as String;
        }
      } on FormatException {
        // fallback
      }
      _throwCustomerException(message, response.statusCode);
    }

    try {
      final body = jsonDecode(response.body);
      if (body is! Map<String, dynamic>) {
        throw const FormatException('Expected JSON object');
      }
      return CustomerPointsHistoryResponse.fromJson(body);
    } on FormatException {
      throw CustomerApiException(
        'Invalid response received from server',
        statusCode: response.statusCode,
      );
    }
  }

  Future<CustomerAccountDeleteResponse> deleteAccount({String? token}) async {
    final effectiveToken = token ?? await _sessionManager.getToken();
    if (effectiveToken == null || effectiveToken.isEmpty) {
      throw const CustomerApiException(
        'Not authenticated: no bearer token available',
        statusCode: 401,
      );
    }

    http.Response response;
    try {
      response = await _client.delete(
        Uri.parse('$_baseUrl/api/v1/customer/account'),
        headers: {
          'Accept': 'application/json',
          'Authorization': 'Bearer $effectiveToken',
        },
      ).timeout(const Duration(seconds: 15));
    } on TimeoutException {
      throw const CustomerApiException(
        'Connection timed out. Please check your network.',
      );
    } on http.ClientException catch (error) {
      throw CustomerApiException('Network error: ${error.message}');
    }

    if (response.statusCode < 200 || response.statusCode >= 300) {
      var message = 'Failed to delete account';
      try {
        final body = jsonDecode(response.body);
        if (body is Map<String, dynamic> && body['detail'] is String) {
          message = body['detail'] as String;
        }
      } on FormatException {
        // Keep status-based message
      }
      _throwCustomerException(message, response.statusCode);
    }

    try {
      final body = jsonDecode(response.body);
      if (body is! Map<String, dynamic>) {
        throw const FormatException('Expected JSON object');
      }
      return CustomerAccountDeleteResponse.fromJson(body);
    } on FormatException {
      throw CustomerApiException(
        'Invalid response received from server',
        statusCode: response.statusCode,
      );
    }
  }

  Never _throwCustomerException(String message, int statusCode) {
    if (statusCode == 401 &&
        SessionRevocationHandler.isSessionRevokedError(message)) {
      SessionRevocationHandler.handleSessionRevocation(role: 'customer');
    }
    throw CustomerApiException(message, statusCode: statusCode);
  }
}
