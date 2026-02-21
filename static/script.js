// Global variables
let doctors = [];
let appointments = [];
let updateInterval;
let currentAppointmentId = null;

// Initialize on page load
$(document).ready(function() {
    loadDoctors();
    loadTodayAppointments();
    startRealTimeUpdates();
    initializeEventListeners();
    
    // Set default time constraints
    const now = new Date();
    const hours = now.getHours();
    const minutes = now.getMinutes();
    
    if (hours >= 17) {
        // After 5 PM, suggest next day
        showNotification('Appointments are only available until 5:00 PM. Please book for tomorrow.', 'warning');
    }
});

// Load doctors from API
function loadDoctors() {
    $.get('/api/doctors')
        .done(function(data) {
            doctors = data;
            const select = $('#doctor');
            select.empty();
            select.append('<option value="">Select a doctor...</option>');
            
            data.forEach(doctor => {
                select.append(`<option value="${doctor.id}">${doctor.name} - ${doctor.specialty}</option>`);
            });
            
            $('#availableDoctors').text(data.length);
        })
        .fail(function(error) {
            console.error('Error loading doctors:', error);
            showNotification('Failed to load doctors', 'error');
        });
}

// Load today's appointments
function loadTodayAppointments() {
    $.get('/api/appointments/today')
        .done(function(data) {
            appointments = data;
            displayAppointments(data);
            $('#todayAppointments').text(data.length);
        })
        .fail(function(error) {
            console.error('Error loading appointments:', error);
        });
}

// Initialize event listeners
function initializeEventListeners() {
    // Emergency checkbox
    $('#emergency').change(function() {
        if(this.checked) {
            $('#emergencyContact').slideDown();
            $('#emergencyContactInput').prop('required', true);
        } else {
            $('#emergencyContact').slideUp();
            $('#emergencyContactInput').prop('required', false);
        }
    });
    
    // Form submission
    $('#appointmentForm').submit(function(e) {
        e.preventDefault();
        bookAppointment();
    });
    
    // Doctor selection change
    $('#doctor').change(function() {
        const doctorId = $(this).val();
        if (doctorId) {
            updateWaitTimeForDoctor(doctorId);
        }
    });
    
    // Preferred time validation
    $('#preferredTime').change(function() {
        const time = $(this).val();
        if (time) {
            const [hours, minutes] = time.split(':');
            if (hours < 9 || hours >= 17) {
                showNotification('Please select a time between 9:00 AM and 5:00 PM', 'warning');
                $(this).val('');
            }
        }
    });
}

// Book appointment
function bookAppointment() {
    const formData = {
        name: $('#name').val().trim(),
        age: parseInt($('#age').val()),
        email: $('#email').val().trim(),
        phone: $('#phone').val().trim(),
        doctor_id: $('#doctor').val(),
        preferred_time: $('#preferredTime').val() || null,
        symptoms: $('#symptoms').val().trim(),
        is_emergency: $('#emergency').is(':checked'),
        emergency_contact: $('#emergencyContactInput').val().trim() || null
    };
    
    // Validate form
    if (!validateForm(formData)) {
        return;
    }
    
    // Show loading
    showLoading();
    $('#submitBtn').prop('disabled', true);
    
    $.ajax({
        url: '/api/appointments',
        method: 'POST',
        contentType: 'application/json',
        data: JSON.stringify(formData),
        success: function(response) {
            hideLoading();
            $('#submitBtn').prop('disabled', false);
            showConfirmation(response);
            $('#appointmentForm')[0].reset();
            $('#emergencyContact').hide();
            loadTodayAppointments();
            updateWaitTimePredictions();
            
            showNotification('Appointment booked successfully!', 'success');
            
            if (response.estimated_wait > 30) {
                showNotification(`Estimated wait time: ${response.estimated_wait} minutes`, 'info');
            }
        },
        error: function(xhr) {
            hideLoading();
            $('#submitBtn').prop('disabled', false);
            const error = xhr.responseJSON || { message: 'Booking failed' };
            showNotification(error.message, 'error');
        }
    });
}

// Validate form data
function validateForm(data) {
    if (!data.name) {
        showNotification('Please enter your name', 'error');
        return false;
    }
    
    if (!data.age || data.age < 0 || data.age > 150) {
        showNotification('Please enter a valid age', 'error');
        return false;
    }
    
    if (!data.email || !isValidEmail(data.email)) {
        showNotification('Please enter a valid email address', 'error');
        return false;
    }
    
    if (!data.phone || !isValidPhone(data.phone)) {
        showNotification('Please enter a valid 10-digit phone number', 'error');
        return false;
    }
    
    if (!data.doctor_id) {
        showNotification('Please select a doctor', 'error');
        return false;
    }
    
    if (!data.symptoms) {
        showNotification('Please describe your symptoms', 'error');
        return false;
    }
    
    if (data.is_emergency && !data.emergency_contact) {
        showNotification('Please provide emergency contact information', 'error');
        return false;
    }
    
    return true;
}

// Helper validation functions
function isValidEmail(email) {
    const re = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
    return re.test(email);
}

function isValidPhone(phone) {
    const re = /^\d{10}$/;
    return re.test(phone.replace(/\D/g, ''));
}

// Handle emergency
function triggerEmergency() {
    const name = prompt('Enter patient name:');
    if (!name) return;
    
    const symptoms = prompt('Describe emergency symptoms:');
    if (!symptoms) return;
    
    const location = prompt('Enter your location (optional):') || 'Unknown';
    const emergencyContact = prompt('Enter emergency contact (optional):') || 'Not provided';
    
    const emergencyData = {
        name: name,
        symptoms: symptoms,
        location: location,
        emergency_contact: emergencyContact
    };
    
    showLoading();
    
    $.ajax({
        url: '/api/emergency',
        method: 'POST',
        contentType: 'application/json',
        data: JSON.stringify(emergencyData),
        success: function(response) {
            hideLoading();
            $('#emergencyMessage').html(`
                <strong>${response.alert}</strong><br>
                Doctor Assigned: ${response.doctor_assigned}
            `);
            $('#emergencyAlert').fadeIn();
            
            // Play alert sound
            playAlertSound();
            
            // Show emergency notification
            showEmergencyNotification(response);
            
            setTimeout(() => {
                $('#emergencyAlert').fadeOut();
            }, 15000);
        },
        error: function(xhr) {
            hideLoading();
            const error = xhr.responseJSON || { message: 'Failed to process emergency' };
            showNotification(error.message, 'error');
        }
    });
}

// Display appointments
function displayAppointments(appointments) {
    const list = $('#appointmentsList');
    
    if (!appointments || appointments.length === 0) {
        list.html(`
            <div class="text-center text-muted py-3">
                <i class="fas fa-calendar fa-3x mb-2"></i>
                <p>No appointments scheduled for today</p>
            </div>
        `);
        return;
    }
    
    let html = '';
    appointments.sort((a, b) => a.time.localeCompare(b.time));
    
    appointments.forEach(apt => {
        const statusClass = apt.status === 'confirmed' ? 'success' : 
                           apt.status === 'cancelled' ? 'danger' : 'warning';
        
        html += `
            <div class="appointment-item ${apt.is_emergency ? 'emergency' : ''} fade-in" 
                 onclick="viewAppointment(${apt.id})">
                <div class="row align-items-center">
                    <div class="col-3">
                        <span class="appointment-time">${apt.time}</span>
                    </div>
                    <div class="col-4">
                        <span class="appointment-doctor">${apt.doctor}</span>
                    </div>
                    <div class="col-3">
                        <span>${apt.patient}</span>
                    </div>
                    <div class="col-2">
                        ${apt.is_emergency ? 
                            '<span class="badge bg-danger">EMERGENCY</span>' : 
                            `<span class="badge bg-${statusClass}">${apt.status}</span>`}
                    </div>
                </div>
            </div>
        `;
    });
    
    list.html(html);
}

// View appointment details
function viewAppointment(appointmentId) {
    $.get(`/api/appointments/${appointmentId}`)
        .done(function(response) {
            if (response.success) {
                const apt = response.appointment;
                showNotification(
                    `Appointment with ${apt.doctor_name} at ${apt.time}`,
                    'info'
                );
            }
        });
}

// Update wait time predictions
function updateWaitTimePredictions() {
    const chart = $('#waitTimeChart');
    const doctorId = $('#doctor').val();
    
    if (!doctorId) {
        chart.html(`
            <div class="text-center text-muted py-3">
                <i class="fas fa-chart-line fa-3x mb-2"></i>
                <p>Select a doctor to see wait times</p>
            </div>
        `);
        return;
    }
    
    $.get(`/api/wait-time/${doctorId}`)
        .done(function(data) {
            const doctor = doctors.find(d => d.id == doctorId);
            if (!doctor) return;
            
            const percentage = (data.current_wait / 60) * 100;
            const waitColor = data.current_wait < 15 ? 'success' : 
                             data.current_wait < 30 ? 'warning' : 'danger';
            
            let html = `
                <h6 class="mb-3">Current Wait Time for ${doctor.name}:</h6>
                <div class="mb-2">
                    <div class="d-flex justify-content-between">
                        <span class="fw-bold">${doctor.name}</span>
                        <span class="text-${waitColor} fw-bold">${data.current_wait} mins</span>
                    </div>
                    <div class="progress mt-2" style="height: 25px;">
                        <div class="progress-bar bg-${waitColor}" 
                             style="width: ${percentage}%">
                            ${data.current_wait} min
                        </div>
                    </div>
                    <small class="text-muted">
                        Patients ahead: ${data.patients_ahead} | 
                        Est. completion: ${data.estimated_completion}
                    </small>
                </div>
            `;
            
            chart.html(html);
            $('#avgWaitTime').text(data.current_wait + ' mins');
        })
        .fail(function() {
            chart.html(`
                <div class="text-center text-muted py-3">
                    <i class="fas fa-exclamation-triangle fa-3x mb-2"></i>
                    <p>Unable to load wait times</p>
                </div>
            `);
        });
}

// Update wait time for specific doctor
function updateWaitTimeForDoctor(doctorId) {
    updateWaitTimePredictions();
}

// Show confirmation modal
function showConfirmation(data) {
    const priorityText = data.priority === 1 ? 'Emergency' :
                        data.priority === 2 ? 'High' :
                        data.priority === 3 ? 'Medium' : 'Normal';
    
    const details = `
        <i class="fas fa-check-circle text-success fa-4x mb-3"></i>
        <h4>Appointment Confirmed!</h4>
        <div class="card bg-light mt-3">
            <div class="card-body text-start">
                <p><strong>Appointment ID:</strong> ${data.appointment_id}</p>
                <p><strong>Scheduled Time:</strong> ${data.allocated_time}</p>
                <p><strong>Estimated Wait:</strong> ${data.estimated_wait} minutes</p>
                <p><strong>Priority Level:</strong> ${priorityText}</p>
                <hr>
                <p class="text-muted small">Please arrive 15 minutes before your appointment time.</p>
            </div>
        </div>
    `;
    
    $('#confirmationDetails').html(details);
    $('#confirmationModal').modal('show');
}

// Add to calendar
function addToCalendar() {
    const timeText = $('#confirmationDetails').find('p:contains("Scheduled Time")').text();
    const time = timeText.split(': ')[1];
    
    if (time) {
        // Create calendar event (simplified - would integrate with calendar API)
        const event = {
            title: 'Healthcare Appointment',
            start: new Date().toISOString().split('T')[0] + 'T' + time + ':00',
            description: 'Medical appointment'
        };
        
        showNotification('Calendar event created! Check your calendar app.', 'success');
        $('#confirmationModal').modal('hide');
    }
}

// Show notification
function showNotification(message, type = 'info') {
    const toastContainer = $('.toast-container');
    const toastId = 'toast-' + Date.now();
    
    const bgColor = type === 'success' ? 'bg-success' :
                    type === 'error' ? 'bg-danger' :
                    type === 'warning' ? 'bg-warning' : 'bg-info';
    
    const icon = type === 'success' ? 'fa-check-circle' :
                 type === 'error' ? 'fa-exclamation-circle' :
                 type === 'warning' ? 'fa-exclamation-triangle' : 'fa-info-circle';
    
    const toast = `
        <div id="${toastId}" class="toast align-items-center text-white ${bgColor} border-0" role="alert">
            <div class="d-flex">
                <div class="toast-body">
                    <i class="fas ${icon} me-2"></i>
                    ${message}
                </div>
                <button type="button" class="btn-close btn-close-white me-2 m-auto" data-bs-dismiss="toast"></button>
            </div>
        </div>
    `;
    
    toastContainer.append(toast);
    const toastElement = document.getElementById(toastId);
    const bsToast = new bootstrap.Toast(toastElement, { delay: 5000 });
    bsToast.show();
    
    setTimeout(() => {
        $(`#${toastId}`).remove();
    }, 6000);
}

// Emergency notification
function showEmergencyNotification(data) {
    showNotification(data.alert, 'error');
}

// Play alert sound
function playAlertSound() {
    try {
        const audio = new Audio('data:audio/wav;base64,//uQRAAAAWMSLwUIYAAsYkXgoQwAEaYLWfkWgAI0wWs/ItAAAGDgYtAgAyN+QWaAAihwMWm4GmmQQAAAAAABAAgA');
        audio.play();
    } catch (e) {
        console.log('Audio play failed:', e);
    }
}

// Show loading
function showLoading() {
    const loading = $(`
        <div id="loading" class="position-fixed top-0 start-0 w-100 h-100 d-flex justify-content-center align-items-center" 
             style="background: rgba(255,255,255,0.8); z-index: 10000;">
            <div class="spinner-border text-primary" style="width: 3rem; height: 3rem;" role="status">
                <span class="visually-hidden">Loading...</span>
            </div>
        </div>
    `);
    
    $('body').append(loading);
}

// Hide loading
function hideLoading() {
    $('#loading').remove();
}

// Real-time updates
function startRealTimeUpdates() {
    updateInterval = setInterval(() => {
        loadTodayAppointments();
        updateWaitTimePredictions();
    }, 30000); // Update every 30 seconds
}

// Clean up on page unload
$(window).on('unload', function() {
    if (updateInterval) {
        clearInterval(updateInterval);
    }
});